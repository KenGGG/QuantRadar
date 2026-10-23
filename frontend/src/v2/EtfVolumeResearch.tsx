import {useEffect,useState} from 'react';
import {Alert,Button,Select,Space,Table,Tag,Typography} from 'antd';

type Account={symbol:string,cooldown:number,cost_multiplier:number,annual_return:number,max_drawdown:number,closed_trades:number,win_rate:number|null,capital_utilization:number};
type Curve={symbol:string,cooldown:number,points:{date:string,total_value:number}[]};
type Trade={symbol:string,cooldown:number,entry_date:string,exit_date:string,reason:string,holding_sessions:number,net_profit:number,net_return:number};
type View={status:string,accepted:boolean,accounts:Account[],curves:Curve[],trades?:Trade[],first_divergences?:{symbol:string,first_nav_divergence:string|null,nav0:number|null,nav60:number|null}[],report?:string,model_feedback?:string,acceptance?:{pending:string[]}};
const percent=(v:number|null)=>v==null?'—':`${(v*100).toFixed(2)}%`;

export default function EtfVolumeResearch(){
 const [view,setView]=useState<View|null>(null),[error,setError]=useState(''),[symbol,setSymbol]=useState('510500.XSHG');
 async function refresh(){try{const r=await fetch('/api/v2/etf-volume-research');if(!r.ok)throw Error(`研究接口 ${r.status}`);setView(await r.json());setError('');}catch(e){setError(String(e));}}
 useEffect(()=>{void refresh();},[]);
 const curves=view?.curves.filter(c=>c.symbol===symbol)??[];
 const all=curves.flatMap(c=>c.points.map(p=>p.total_value));
 const low=Math.min(500000,...all),high=Math.max(500001,...all);
 const colors=['#1677ff','#52a03b','#a45ada','#d78a14','#d43868','#188c8c'];
 function download(){const blob=new Blob([JSON.stringify(view,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='etf-volume-research.json';a.click();URL.revokeObjectURL(url);}
 return <section style={{maxWidth:1400,margin:'auto'}}>
  <Space wrap><Typography.Title level={3}>ETF放量策略 · 三轮研究</Typography.Title><Button onClick={()=>void refresh()}>刷新结果</Button><Button disabled={!view} onClick={download}>导出当前证据</Button></Space>
  {error&&<Alert type="error" message={error}/>}
  <Alert showIcon type={view?.accepted?'success':'warning'} message={view?.accepted?'第一轮已验收':'第一轮尚未验收'} description="研究顺序：冷却机制 → 买入规则 → 退出规则。当前为有条件诊断账户；七账户均值不等于跨ETF组合。"/>
  <p><Tag>阶段1：冷却对照</Tag><Tag>阶段2：待解锁</Tag><Tag>阶段3：待解锁</Tag>模型反馈：{view?.model_feedback==='available'?'已保存':'尚未取得'}</p>
  {view?.acceptance?.pending?.length? <Alert type="info" message="待完成验收项" description={view.acceptance.pending.join('；')}/>:null}
  <Table<Account> rowKey={r=>`${r.symbol}-${r.cooldown}-${r.cost_multiplier}`} dataSource={view?.accounts??[]} size="small" scroll={{x:900}} pagination={{pageSize:14}} columns={[
   {title:'ETF',dataIndex:'symbol'},{title:'冷却记录',dataIndex:'cooldown'},{title:'成本倍数',dataIndex:'cost_multiplier'},
   {title:'净年化',dataIndex:'annual_return',render:percent},{title:'最大回撤',dataIndex:'max_drawdown',render:percent},
   {title:'平仓数',dataIndex:'closed_trades'},{title:'胜率',dataIndex:'win_rate',render:percent},{title:'资金利用率',dataIndex:'capital_utilization',render:percent}
  ]}/>
  <Space wrap><Typography.Title level={4}>连续账户净值 · 原成本</Typography.Title><Select value={symbol} onChange={setSymbol} options={[...new Set(view?.accounts.map(a=>a.symbol)??[])].map(value=>({value,label:value}))}/></Space>
  <p>纵轴范围：{low.toFixed(0)}—{high.toFixed(0)}元；横轴按原始交易记录顺序。开发期与后段历史均已被查看，不是未见测试。</p>
  <svg role="img" aria-label={`${symbol}六组冷却账户净值`} viewBox="0 0 1000 300" style={{width:'100%',background:'#f7f9fc',border:'1px solid #ddd'}}>
   {curves.map((c,i)=><polyline key={c.cooldown} fill="none" stroke={colors[i%colors.length]} strokeWidth="1.5" points={c.points.map((p,j)=>`${10+j/Math.max(1,c.points.length-1)*980},${290-(p.total_value-low)/(high-low)*280}`).join(' ')}/>)}
  </svg>
  <Space wrap>{curves.map((c,i)=><Tag key={c.cooldown} color={colors[i%colors.length]}>{c.cooldown}根</Tag>)}</Space>
  <Typography.Title level={4}>0根与60根首次净值分歧</Typography.Title>
  <Table rowKey="symbol" size="small" pagination={false} dataSource={view?.first_divergences?.filter(d=>d.symbol===symbol)??[]} columns={[{title:'ETF',dataIndex:'symbol'},{title:'首处分歧日期',dataIndex:'first_nav_divergence'},{title:'0根净值',dataIndex:'nav0',render:v=>v==null?'—':v.toFixed(2)},{title:'60根净值',dataIndex:'nav60',render:v=>v==null?'—':v.toFixed(2)}]}/>
  <Typography.Title level={4}>逐笔已平仓交易 · 原成本</Typography.Title>
  <p>净损益包含费用及持有期间应计分红；期末未平仓不计入下表。不同账户的金额差异包含资金路径影响。</p>
  <Table<Trade> rowKey={r=>`${r.cooldown}-${r.entry_date}-${r.exit_date}`} dataSource={view?.trades?.filter(t=>t.symbol===symbol)??[]} size="small" scroll={{x:850}} pagination={{pageSize:12}} columns={[
   {title:'冷却',dataIndex:'cooldown'},{title:'买入日期',dataIndex:'entry_date'},{title:'卖出日期',dataIndex:'exit_date'},
   {title:'退出原因',dataIndex:'reason'},{title:'持有交易日',dataIndex:'holding_sessions'},
   {title:'净损益',dataIndex:'net_profit',render:v=>v.toFixed(2)},{title:'净收益率',dataIndex:'net_return',render:percent}
  ]}/>
  <details><summary>研究报告与局限</summary><pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{view?.report??'尚无报告'}</pre></details>
 </section>;
}
