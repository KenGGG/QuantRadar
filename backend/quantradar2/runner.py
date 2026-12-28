"""One trusted strategy, one process, BulletTrade native backtest and reports."""
from __future__ import annotations
import argparse,dataclasses,hashlib,json,math,os,sys,traceback
from datetime import date,datetime
from pathlib import Path
from .runtime import Runtime,engine_identity


def plain(value):
    if dataclasses.is_dataclass(value):return plain(dataclasses.asdict(value))
    if isinstance(value,dict):return {str(k):plain(v) for k,v in value.items()}
    if isinstance(value,(list,tuple,set)):return [plain(v) for v in value]
    if isinstance(value,(date,datetime,Path)):return str(value)
    if isinstance(value,float) and not math.isfinite(value):return None
    if value is None or isinstance(value,(str,int,float,bool)):return value
    return {"type":type(value).__name__,"value":"unknown"}


def write_json(path,value):
    pending=path.with_suffix(path.suffix+".tmp")
    pending.write_text(json.dumps(plain(value),ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    pending.replace(path)


def previous_capital_reader_snapshot(prior, environment):
    """The pre-1990 DAT tail fix changes ingestion only, not frozen execution.

    Allow only the known preceding build, with its numerical modules intact.
    The provider still verifies the full task identity and snapshot manifest.
    This compatibility check is never used when preparing new data.
    """
    if prior.get("adapter_fingerprint") != "a9d39a6fa042b7764ddb2e305ffe37768cf004c51a232b5ab2c7491ff6836596":
        return False
    if any(prior.get(k) != environment.get(k) for k in (
        "source_fingerprint", "native_config_fingerprint", "dependency_versions", "engine_sha256"
    )):
        return False
    digest = hashlib.sha256()
    for name in ("runtime.py", "data_service.py", "provider.py", "frozen.py", "prepared.py",
                 "compat_engine.py", "dynamic_prepared.py", "dynamic_plan.py", "fundamental_query.py",
                 "qmt_history.py", "qmt_files.py", "qmt_session_archive.py", "hub_history.py", "hub_sources.py"):
        digest.update(name.encode())
        digest.update((Path(__file__).parent / name).read_bytes())
    return (digest.hexdigest() == "988c0619dbfea48c31721efea37bce58dafc2c9138e18705b9a89e3ee15a85b0"
            and hashlib.sha256(Path(__file__).with_name("qmt_quarterly.py").read_bytes()).hexdigest()
            == "6cfa07748f591150e2a78346efeb6422edc9f134cd03c7147ecf0fd0e3bad274")


def execute(run_dir:Path,runtime:Runtime):
    import psutil
    write_json(run_dir/"runner-process.json",{"pid":os.getpid(),"process_created":psutil.Process().create_time()})
    environment=engine_identity()
    write_json(run_dir/"environment.json",environment)
    request=json.loads((run_dir/"request.json").read_text(encoding="utf-8"))
    source=(run_dir/"strategy.py").read_text(encoding="utf-8")
    if not source.strip():raise ValueError("Empty strategy source")
    from .data_service import connect as connect_data
    from .frozen import Recorder,Replay,FrozenProvider,canonical
    from bullet_trade.data.api import set_data_provider
    mode=request.get("data_mode","live")
    if mode not in {'prepared','replay'}:
        raise ValueError('所有回测必须先缓存数据；在线执行模式已禁用，请重新提交预准备任务')
    reference=request.get("reference_date",date.today().isoformat())
    date.fromisoformat(reference)
    frozen_request={k:v for k,v in request.items() if k not in {"data_mode","frozen_source_run_id","data_check"}}
    from bullet_trade.utils.env_loader import get_live_trade_config
    market=get_live_trade_config()
    engine_policy={"strict_data":True,"market_buy_price_percent":float(market.get("market_buy_price_percent",.00246/2)),
        "market_sell_price_percent":float(market.get("market_sell_price_percent",-.00246/2)),
        "scheduler_market_periods":market.get("scheduler_market_periods")}
    identity={"adapter_fingerprint":environment["adapter_fingerprint"],"native_config_fingerprint":environment["native_config_fingerprint"],
        "engine_policy":engine_policy,"request_sha256":hashlib.sha256(canonical(frozen_request)).hexdigest(),
        "strategy_sha256":hashlib.sha256(source.encode()).hexdigest(),"source_fingerprint":environment["source_fingerprint"],
        "dependencies":environment["dependency_versions"],"reference_date":reference}
    if mode=="replay":
        original=runtime.run_dir(request["frozen_source_run_id"])
        # Audited compatibility for non-numerical changes to older snapshots.
        prior=json.loads((original/'environment.json').read_text(encoding='utf-8'))
        baseline='43f0bae77c0da2848da4196caf6827929556b931148f0315b7a81fa85270dd75'
        numerical=hashlib.sha256()
        for name in ['provider.py','prepared.py','compat_engine.py','frozen.py']:
            numerical.update(name.encode());numerical.update((Path(__file__).parent/name).read_bytes())
        if (prior.get('adapter_fingerprint')==baseline and
            numerical.hexdigest()=='c0df5476e0907a7b22c0bd498d412992386c2588aeaee1ba645a3eac1b6febc7' and all(prior.get(k)==environment.get(k) for k in
            ['source_fingerprint','native_config_fingerprint','dependency_versions','engine_sha256'])):
            identity['adapter_fingerprint']=baseline
        if previous_capital_reader_snapshot(prior, environment):
            identity['adapter_fingerprint']=prior['adapter_fingerprint']
        if (original/'prepared'/'dynamic-manifest.json').exists():
            from .dynamic_prepared import DynamicProvider
            provider=DynamicProvider(original/'prepared',identity)
        elif (original/'prepared'/'dataset-manifest.json').exists():
            from .prepared import PreparedProvider
            provider=PreparedProvider(original/'prepared',identity)
        else:
            frozen=original/"frozen"
            provider=FrozenProvider(Replay(frozen,identity))
    elif mode=="prepared":
        from .prepared import prepare,requirements,PreparedProvider
        from .auto_plan import resolve_requirements
        plan,origin=resolve_requirements(source,request.get('data_requirements'),request.get('extras'),request.get('benchmark'))
        from .research_check import assess,require
        require(assess(source,request,plan))
        write_json(run_dir/'data_plan.json',dict(plan,origin=request.get('data_requirements_origin',origin)))
        print('[DATA] System data plan: '+json.dumps(plan),flush=True)
        live=[]
        def connect():
            remote=connect_data(runtime)
            live.append(remote)
            raw=remote._connection.request('admin.health',{},timeout=15)
            health=raw.get('value',raw)
            if health.get('features')!=['data'] or health.get('backend_type')!='big_qmt':
                raise RuntimeError('Backtest requires the dedicated data-only big QMT service')
            return remote
        if plan.get('kind')=='historical_equity':
            from .dynamic_prepared import prepare as prepare_dynamic,DynamicProvider
            stats=prepare_dynamic(request,plan,run_dir/'prepared',runtime.root/'data-cache',identity)
            print('[DATA] Validating frozen dynamic provider',flush=True)
            provider=DynamicProvider(run_dir/'prepared',identity)
            print('[DATA] Frozen dynamic provider ready',flush=True)
        else:
            try:
                stats=prepare(connect,request,plan,
                    run_dir/'prepared',runtime.root/'data-cache',
                    {k:environment[k] for k in ['adapter_fingerprint','source_fingerprint','native_config_fingerprint','dependency_versions']},identity)
            finally:
                for remote in live:remote._connection.close()
            provider=PreparedProvider(run_dir/'prepared',identity)
        write_json(run_dir/'data_preparation.json',dict(stats,network_fallback=False))
    else:
        provider=connect_data(runtime)
        try:
            raw=provider._connection.request("admin.health",{},timeout=15)
            health=raw.get("value",raw)
            if health.get("features")!=["data"] or health.get("backend_type")!="big_qmt":
                raise RuntimeError("Backtest requires the dedicated data-only big QMT service")
            if mode=="record":provider._connection=Recorder(provider._connection,run_dir/"frozen",identity)
        except BaseException:
            provider._connection.close();raise
    try:
        if mode=='prepared':
            from .research_check import prepared_check,require
            checked=prepared_check(provider.dataset,request,plan)
            write_json(run_dir/'data_health.json',checked)
            require(checked)
        set_data_provider(provider)
        print('[ENGINE] Loading native engine and reporting modules',flush=True)
        from .compat_engine import JoinQuantBacktestEngine as BacktestEngine
        from bullet_trade.core.settings import get_settings
        from bullet_trade.core.analysis import generate_report
        from bullet_trade.reporting import generate_cli_report
        # Native 0.10.0 ignores constructor benchmark. Apply the webpage default
        # through its public setting API, only when the strategy did not set one.
        bootstrap = "exec(compile(open(" + repr(str(run_dir/"strategy.py")) + ", encoding='utf-8').read(), " + repr(str(run_dir/"strategy.py")) + ", 'exec'), globals())\n"
        bootstrap += "_user_initialize = globals().get('initialize')\ndef initialize(context):\n    from datetime import date as _date\n    set_option('fq_ref_date', _date.fromisoformat(" + repr(reference) + "))\n    if _user_initialize: _user_initialize(context)\n    from bullet_trade.core.settings import get_settings, set_benchmark\n    if get_settings().benchmark is None and " + repr(request.get("benchmark")) + ":\n        set_benchmark(" + repr(request.get("benchmark")) + ")\n"
        (run_dir/"bootstrap.py").write_text(bootstrap,encoding="utf-8")
        engine=BacktestEngine(strict_data=True,strategy_file=str(run_dir/"bootstrap.py"),start_date=request["start_date"],
            end_date=request["end_date"],frequency=request.get("frequency","day"),
            initial_cash=request.get("initial_cash",500000),benchmark=request.get("benchmark"),
            extras=request.get("extras",{}),log_file=str(run_dir/"backtest.log"))
        print('[ENGINE] Running original strategy',flush=True)
        result=engine.run()
        if mode in {"record","replay","prepared"} and provider._connection.errors:
            raise RuntimeError("Frozen input validation failed: "+"; ".join(provider._connection.errors))
        log_text=(run_dir/"backtest.log").read_text(encoding="utf-8",errors="replace")
        callback_failures=[line for line in log_text.splitlines() if "[ERROR]" in line and
            ("\u51fd\u6570\u6267\u884c\u5931\u8d25" in line or "\u5b9a\u65f6\u4efb\u52a1\u6267\u884c\u5931\u8d25" in line)]
        if callback_failures:raise RuntimeError("Strategy callback failed: "+callback_failures[0])
        settings=get_settings()
        effective={"engine_policy":engine_policy,"request":request,"benchmark":(result.get("meta") or {}).get("benchmark",settings.benchmark),
            "data_limitations":["Historical price limits unavailable: native BulletTrade estimates apply; historical ST/listing limits not qualified"],
            "settings":{key:plain(getattr(settings,key,None)) for key in
                ["options","order_cost","order_cost_overrides","slippage","slippage_map","subportfolios"]}}
        if getattr(provider,'dataset',{}).get('kind')=='historical_equity':
            effective['data_limitations']=provider.dataset['limitations']
            effective['execution_model']=provider.dataset['execution_model']
            write_json(run_dir/'financial_queries.json',provider.query_audit)
            write_json(run_dir/'selection_audit.json',list(getattr(engine,'dynamic_selection_audit',{}).values()))
            write_json(run_dir/'approximation.json',{'execution_model':provider.dataset['execution_model'],
                'limitations':provider.dataset['limitations'],'source':'QMT frozen raw files',
                'securities':len(provider.symbols),'missing_files':provider.dataset['missing']})
        write_json(run_dir/"effective_config.json",effective)
        if result.get("daily_records") is None or result["daily_records"].empty:
            raise ValueError("Backtest returned no daily records")
        generate_report(result,output_dir=str(run_dir),gen_images=True,gen_csv=True,gen_html=True)
        generate_cli_report(input_dir=str(run_dir),output_path=str(run_dir/"standard_report.html"),fmt="html",title=request.get("strategy_name","Strategy"))
        if request.get('execution_model')=='daily_open_approximation':
            import re
            banner='<aside style="padding:16px;background:#fff3cd;color:#664d03;font-size:16px">日线近似回测。盘中委托按当日开盘价模拟，未使用真实分钟成交数据。日终按收盘价估值。完整假设见 approximation.json。</aside>'
            for name in ['report.html','standard_report.html']:
                path=run_dir/name
                path.write_text(re.sub(r'(<body[^>]*>)',lambda m:m.group(1)+banner,path.read_text(encoding='utf-8'),count=1),encoding='utf-8')
        for name in ["metrics.json","daily_records.csv","report.html","standard_report.html"]:
            if not (run_dir/name).is_file():raise RuntimeError("Native report artifact missing: "+name)
        if mode == "prepared":
            files = {}
            for path in sorted((run_dir/"prepared").rglob("*")):
                if path.is_file():
                    with path.open("rb") as source:
                        files[path.relative_to(run_dir).as_posix()] = hashlib.file_digest(source, "sha256").hexdigest()
            write_json(run_dir/"prepared_archive.json", files)
        if mode == "record":
            import zipfile
            with zipfile.ZipFile(run_dir/"frozen_data.zip","w",compression=zipfile.ZIP_DEFLATED) as archive:
                folder='prepared' if mode=='prepared' else 'frozen'
                for path in sorted((run_dir/folder).rglob('*')):
                    if path.is_file():archive.write(path,folder+'/'+str(path.relative_to(run_dir/folder)))
        if mode=="replay":write_json(run_dir/"replay_validation.json",{"source_run":request["frozen_source_run_id"],"network_fallback":False,"used_requests":len(provider._connection.used)})
        artifacts=[]
        for path in sorted(run_dir.iterdir()):
            if path.is_file() and path.name not in {"completion.json","stdout.log"} and not path.name.endswith(".tmp"):
                artifacts.append({"name":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"bytes":path.stat().st_size})
        write_json(run_dir/"completion.json",{"status":"SUCCEEDED","artifacts":artifacts})
        return 0
    finally:provider._connection.close()


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--run-dir",type=Path,required=True)
    args=parser.parse_args();run_dir=args.run_dir.resolve();run_dir.mkdir(parents=True,exist_ok=True)
    try:return execute(run_dir,Runtime.from_env())
    except BaseException as error:
        traceback.print_exc()
        write_json(run_dir/"completion.json",{"status":"FAILED","error":type(error).__name__+": "+str(error),"artifacts":[]})
        return 1

if __name__=="__main__":raise SystemExit(main())
