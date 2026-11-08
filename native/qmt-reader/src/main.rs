//! Minimal file-only JSON bridge. No SDK, networking, downloads or services.
use std::{env, fs, io::{self, Read, BufRead, Write}, path::Path};
use qmt_parser::{FinanceData, FinanceReader};
use serde_json::{Value, json};

const REV: &str = "0862d09de5bcf6fc489b5d1db75d774139cff06e";

fn parse(request: &Value) -> Result<Value, Box<dyn std::error::Error>> {
    let operation = request["operation"].as_str().ok_or("Missing operation")?;
    if operation == "version" {
        return Ok(json!({"bridge":"0.2.0","qmt_parser_revision":REV,"default_features":false,
                         "daily_metadata_sentinel":"0x7ffffffffffffffe"}));
    }
    let path = Path::new(request["path"].as_str().ok_or("Missing path")?);
    if operation == "dividend_snapshot" {
        // LevelDB can acquire locks/write recovery files. Only permit a copy
        // inside this task's workspace, never the running QMT directory.
        let allowed = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../var/kronos/dividend-snapshots").canonicalize()?;
        let resolved = path.canonicalize()?;
        if !resolved.starts_with(&allowed) {return Err("Dividend DB requires an isolated workspace snapshot".into());}
        let mut db = qmt_parser::dividend::DividendDb::new(&resolved)?;
        let symbols = request["symbols"].as_array().ok_or("Missing symbols")?;
        let mut output = Vec::new();
        for value in symbols {
            let symbol = value.as_str().ok_or("Invalid symbol")?;
            let (code, market) = symbol.split_once('.').ok_or("Invalid symbol")?;
            if code.len() != 6 || !code.chars().all(|c|c.is_ascii_digit()) || !["SH","SZ","BJ"].contains(&market) {return Err("Invalid symbol".into());}
            let records = db.query(market, code)?;
            output.push(json!({"symbol":symbol,"events":records.iter().map(|r| json!({
                "date":r.ex_dividend_date.to_string(),"record_date":r.record_date.map(|d|d.to_string()),
                "interest":r.interest,"stock_bonus":r.stock_bonus,"stock_gift":r.stock_gift,
                "allot_num":r.allot_num,"allot_price":r.allot_price,"gugai":r.gugai,
                "unknown64_raw":r.unknown64_raw,"adjust_factor":r.adjust_factor,"timestamp_raw":r.timestamp_raw
            })).collect::<Vec<_>>()}));
        }
        return Ok(json!({"source":"qmt-parser isolated dividend snapshot","qmt_parser_revision":REV,"operation":operation,"rows":output}));
    }
    let size = fs::metadata(path)?.len();
    let rows: Vec<Value> = match operation {
        "daily" => {
            if size % 64 != 0 && size % 64 != 8 {return Err("Unsupported daily trailer/layout".into());}
            // This exact leading special record is BigQMT metadata, not a quote.
            // Never skip an arbitrary bad/future-dated market record.
            let bytes = fs::read(path)?;
            let metadata = bytes.starts_with(&0x7fff_ffff_ffff_fffe_u64.to_le_bytes());
            let start = if metadata {
                if bytes.len() < 64 {return Err("Truncated daily metadata record".into());}
                64
            } else { 0 };
            let records: Result<Vec<_>, _> = qmt_parser::day::DailyReader::new(
                io::Cursor::new(&bytes[start..]), None, None).collect();
            records?.iter().map(|r| json!({
                "timestamp_ms":r.timestamp_ms,"open":r.open,"high":r.high,"low":r.low,"close":r.close,
                "volume":r.volume,"amount":r.amount,"open_interest":r.open_interest,"file_pre_close":r.file_pre_close
            })).collect()
        },
        "minute" => {
            if size % 64 != 0 && size % 64 != 8 {return Err("Unsupported minute trailer/layout".into());}
            qmt_parser::parse_min_to_structs(path)?.iter().map(|r| json!({
                "timestamp_ms":r.timestamp_ms,"open":r.open,"high":r.high,"low":r.low,"close":r.close,
                "volume":r.volume,"amount":r.amount,"open_interest":r.open_interest,"file_pre_close":r.pre_close
            })).collect()
        },
        "finance" => FinanceReader::read_file(path)?.iter().map(|r| {
            // Keep column order and duplicates: reverse-engineered names aren't
            // a reason to silently collapse two distinct financial columns.
            let data = match &r.data {
                FinanceData::Report{columns} => json!({"kind":"report","column_names":r.column_names(),"values":columns}),
                FinanceData::Ratios{ratios} => json!({"kind":"ratios","column_names":r.column_names(),"values":ratios}),
                FinanceData::Capital{total_share,flow_share,restricted,free_float_share} => json!({
                    "kind":"capital","total_share":total_share,"flow_share":flow_share,"restricted":restricted,"free_float_share":free_float_share}),
                FinanceData::HolderCount{total_holders,a_holders,b_holders,h_holders,float_holders,other_holders} => json!({
                    "kind":"holders","total_holders":total_holders,"a_holders":a_holders,"b_holders":b_holders,
                    "h_holders":h_holders,"float_holders":float_holders,"other_holders":other_holders}),
                FinanceData::TopHolder{holders} => json!({"kind":"top_holders","holders":holders.iter().map(|h| json!({
                    "name":h.name,"holder_type":h.holder_type,"hold_amount":h.hold_amount,"change_reason":h.change_reason,
                    "hold_ratio":h.hold_ratio,"share_type":h.share_type,"rank":h.rank})).collect::<Vec<Value>>()}),
            };
            json!({"file_type":r.file_type as u16,"report_date":r.report_date.to_rfc3339(),
                   "announce_date":r.announce_date.to_rfc3339(),"data":data})
        }).collect(),
        _ => return Err("Unsupported read-only operation".into()),
    };
    let after = fs::metadata(path)?;
    if size != after.len() {return Err("Source changed during read".into());}
    Ok(json!({"source":"qmt-parser","qmt_parser_revision":REV,"operation":operation,"rows":rows}))
}

fn main() {
    if env::args().any(|a| a == "--version") {
        println!("{}", parse(&json!({"operation":"version"})).unwrap());return;
    }
    if env::args().any(|a| a == "--stream") {
        // Same pinned parser, one request/response per line. Used for large
        // offline universes without spawning one Windows process per file.
        let stdin = io::stdin();
        let stdout = io::stdout();
        let mut out = stdout.lock();
        for line in stdin.lock().lines() {
            let result = line.map_err(|e| e.to_string())
                .and_then(|s| serde_json::from_str::<Value>(&s).map_err(|e| e.to_string()))
                .and_then(|request| parse(&request).map_err(|e| e.to_string()));
            let value = match result { Ok(v) => v, Err(e) => json!({"error":e}) };
            writeln!(out, "{value}").unwrap();out.flush().unwrap();
        }
        return;
    }
    let mut input = String::new();
    let result = io::stdin().read_to_string(&mut input).map_err(|e| e.to_string())
        .and_then(|_| serde_json::from_str::<Value>(&input).map_err(|e| e.to_string()))
        .and_then(|request| parse(&request).map_err(|e| e.to_string()));
    match result {
        Ok(value) => println!("{value}"),
        Err(error) => {println!("{}",json!({"error":error}));std::process::exit(2);}
    }
}
