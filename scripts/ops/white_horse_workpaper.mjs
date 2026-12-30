// Offline export of one checked, dated White Horse snapshot. JSON on stdin.
import fs from 'node:fs/promises';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { FileBlob, SpreadsheetFile, Workbook } from '@oai/artifact-tool';

const p = JSON.parse(readFileSync(0, 'utf8'));
const target = process.argv[2];
const verify = process.argv.includes('--verify');
const base = p.rows.filter(r => r.base);
const winners = base.filter(r => r.rank).sort((a, b) => a.rank - b.rank);
assert.equal(p.schema_version, 1);
assert.equal(p.rows.length, 300);
assert.equal(p.closes.length, 220);
assert.equal(base.length, p.counts.base);
assert.equal(winners.length, p.counts.ranked || 0);
const end = base.length + 8;
const wb = Workbook.create();
const sheetNames = ['基础名单', '成分核对', '指数温度', '财务计算', '入选排名', '规则核对', '模拟持仓'];
const [list, members, temp, fin, ranks, rules, held] = sheetNames.map(name => wb.worksheets.add(name));
const ink = '#142F4C', blue = '#1D4ED8', green = '#08704B', teal = '#0F766E';
const muted = '#52677C', pale = '#E9F1FA', amber = '#92400E', warn = '#FFF1D5';
const fmtMoney = '#,##0.00;[Red](#,##0.00);0.00', fmtN = '#,##0;[Red](#,##0);0';
const pct = '0.0000"%";[Red](0.0000"%");0.0000"%"';
const fmt6 = '0.000000;[Red](0.000000);0.000000';
const t = {cold:'冷', warm:'温', hot:'热'};
const stage = {ranked:'入选', rejected:'条件未通过', missing:'财务待核验', excluded:'基础剔除', unknown:'行情待核验'};
const dateNumber = value => {
  if (!value) return null;
  const iso = String(value).replace(/^(\d{4})(\d\d)(\d\d)$/, '$1-$2-$3');
  const stamp = Date.parse(iso + 'T00:00:00Z');
  return Number.isFinite(stamp) && new Date(stamp).toISOString().slice(0,10) === iso ? stamp / 86400000 + 25569 : null;
};
const safe = name => /^[\s]*[=+@-]/.test(name) ? "'" + name : name;
const val = (s, a, value) => { s.getRange(a).values = [[value]]; };
const formula = (s, a, expression) => { s.getRange(a).formulas = [['=' + expression]]; };
const font = (s, a, color, bold = false, size = 10) => {
  s.getRange(a).format.font = {name:'Helvetica Neue', size, bold, color};
};
function block(s, a, fill, color = ink) {
  s.getRange(a).format.fill = fill;
  font(s, a, color, true);
}
function num(s, addresses, code) {
  for (const address of addresses.split(' ')) s.getRange(address).setNumberFormat(code);
}
function configure(s, name, title, widths, n, freeze = true) {
  s.showGridLines = false;
  const last = widths.length<26 ? String.fromCharCode(65 + widths.length) : 'A'+String.fromCharCode(39+widths.length);
  const area = s.getRange('A1:' + last + n);
  area.format.font = {name:'Helvetica Neue', size:10, color:'#101820'};
  area.format.rowHeight = 19;
  area.format.verticalAlignment = 'center';
  [2.5, ...widths].forEach((width, i) => { s.getCell(0, i).format.columnWidth = width; });
  s.getRange('B2:' + last + '2').format.borders = {bottom:{style:'thin', color:'#6897BB'}};
  val(s,'B2',title);
  font(s,'B2',ink,true,14);
  s.getRange('B2').format.rowHeight = 30;
  val(s,'B3',name);
  font(s,'B3',teal,true);
  s.getRange('B4').format.rowHeight = 7;
  if (freeze) s.freezePanes.freezeRows(8);
}
function banner(s, text, last, row = 5, warning = false) {
  val(s, 'B' + row, text);
  block(s, 'B'+row+':'+last+row, warning ? warn : pale, warning ? amber : ink);
  val(s, 'A'+row, '×');
  font(s, 'A'+row, '#A4B3C1');
  s.getRange('B'+row).format.rowHeight = 23;
}
function headers(s, values, name, n, last, filter = true) {
  const span = 'B8:' + last + '8';
  s.getRange(span).values = [values];
  if (filter) {
    const table = s.tables.add('B8:' + last + n, true, name);
    table.style = 'TableStyleLight9';
    table.showFilterButton = true;
  }
  block(s, span, ink, '#FFFFFF');
  s.getRange(span).format.horizontalAlignment = 'center';
  s.getRange(span).format.rowHeight = 25;
}
function writeFormulas(s, span, templates, count = base.length) {
  s.getRange(span).formulas = Array.from({length:count}, (_, offset) =>
    templates.map(f => '=' + f.replaceAll('~', String(offset + 9)).replaceAll('§', String(end))));
}
function mark(s, range, test, fill, color) {
  s.getRange(range).conditionalFormats.addCustom(test, {fill, font:{color, bold:true}});
}
function note(s, address, text) {
  val(s,address,text);
  font(s,address,muted);
}
const date = p.trade_date;
const when = date + ' 收盘';
const caution = p.complete_for_delivery ? '通过数据核验，排名按策略条件计算。' : '存在待核验数据，排名仅供复核，暂停操作建议。';

configure(list,'基础名单','白马冷热切换    /    沪深 300 基础池     ' + date,
  [10,16,17,15,13,14,15,18,16,17,12,55],end);
banner(list,when + '    从 ' + p.rows.length + ' 只成分中保留 ' + base.length +
  ' 只沪深主板股票，按代码升序排列。序号只表示名单顺序。','M');
banner(list,caution + '  逐项计算见「财务计算」，所有成分的保留或剔除原因见「成分核对」。','M',6,!p.complete_for_delivery);
headers(list,['序号','证券代码','证券简称','板块','风险标记','交易状态','收盘价 / 元','成交量 / 股','模拟持有 / 股','复算结果','排名','冻结时的核验说明'],'BaseUniverse',end,'M');
list.getRange('B9:J'+end).values = base.map((r,i)=>[i+1,r.symbol,safe(r.name),r.board,
  r.st || '正常','可交易',r.close,r.volume,r.held_shares]);
list.getRange('M9:M'+end).values = base.map(r=>[r.reasons.join('，') || '通过全部条件']);
writeFormulas(list,'K9:L'+end,[
  "INDEX('财务计算'!$U$9:$U$§,MATCH(C~,'财务计算'!$B$9:$B$§,0))",
  "IF(K~=\"入选\",INDEX('财务计算'!$W$9:$W$§,MATCH(C~,'财务计算'!$B$9:$B$§,0)),\"\")"
]);
font(list,'C9:J'+end,blue);
font(list,'K9:L'+end,green,true);
num(list,'H9:H'+end,fmtMoney);
num(list,'I9:J'+end,fmtN);
mark(list,'K9:L'+end,'=$K9="入选"','#DBF4ED',teal);
mark(list,'C9:M'+end,'=$K9="财务待核验"',warn,amber);
list.getRange('M9:M'+end).format.wrapText=true;
base.forEach((r,i)=>{ if (r.reasons.join('，').length > 23) list.getRange('M'+(i+9)).format.rowHeight = 17 * Math.ceil(r.reasons.join('，').length/22); });

configure(members,'成分核对','成分核对    /    原始成分、板块与交易状态     ' + date,
  [16,18,15,15,20,17,18,16,18,44],308);
banner(members,'逐只按板块、风险标记和交易状态筛选。前一步已剔除时，后续字段记作未判断。','K');
note(members,'B6','无成交日线按策略暂停交易。缺少有效日线的股票单列待核验，不沿用前收盘。');
headers(members,['证券代码','证券简称','板块','风险标记','当日交易状态','收盘价 / 元','成交量 / 股','基础池判断','原始结论','基础剔除或待核验原因'],'Members',308,'K');
members.getRange('B9:H308').values = p.rows.map(r=>[r.symbol,safe(r.name),r.board,
  r.st===null?'未判断':r.st || '正常',r.paused===null?(r.status==='unknown'?'行情待核验':'未判断'):r.paused?'停牌或无成交':'可交易',r.close,r.volume]);
writeFormulas(members,'I9:I308',[
  'IF(AND(D~<>"沪市主板",D~<>"深市主板"),"剔除",IF(E~<>"正常","剔除",IF(F~="可交易","保留",IF(F~="行情待核验","待核验","剔除"))))'
],300);
members.getRange('J9:K308').values = p.rows.map(r=>[r.base?'保留':r.status==='unknown'?'待核验':'剔除',r.base?'':r.reasons.join('，')]);
font(members,'B9:H308',blue);
num(members,'G9:G308',fmtMoney);
num(members,'H9:H308',fmtN);
mark(members,'I9:J308','=$I9<>$J9',warn,amber);

configure(temp,'指数温度','沪深 300    /    220 个交易日收盘价与市场温度',[17,17,4,26,20,62],228);
banner(temp,p.index.start + ' 至 ' + date + '    以最近 5 日均值判断温度，单日收盘位置仅用于对照。','G');
headers(temp,['交易日','收盘点位'],'IndexHistory',228,'C',false);
temp.getRange('B9:C228').values = p.closes.map(r=>[dateNumber(r.day),r.close]);
num(temp,'B9:B228','yyyy-mm-dd');
num(temp,'C9:C228','#,##0.000');
font(temp,'B9:C228',blue);
temp.getRange('E8:G8').values=[['指标','结果','判断方法']];
block(temp,'E8:G8',ink,'#FFFFFF');
const measures = [
 ['220 日最低','MIN(C9:C228)','按收盘点位取区间最低值'],
 ['220 日最高','MAX(C9:C228)','按收盘点位取区间最高值'],
 ['最新收盘','C228','当日已收盘'],
 ['最近 5 日均值','AVERAGE(C224:C228)','策略使用这个均值判断位置'],
 ['均值位置','IF(F10=F9,0.5,(F12-F9)/(F10-F9))','低于 20% 为冷，高于 90% 为热'],
 ['单日收盘位置','IF(F10=F9,0.5,(F11-F9)/(F10-F9))','单日收盘与区间最低值之差除以区间振幅'],
 ['60 日最高反弹','MAX(C169:C228)/F9-1','处于中间区间且反弹超过 20% 时转温'],
 ['上次调仓温度',null,'其余情形沿用上次调仓温度'],
 ['本次温度','IF(COUNT(C9:C228)<>220,"待核验",IF(F13<F19,"冷",IF(F13>F20,"热",IF(F15>F21,"温",F16))))','财务门槛随本次温度切换'],
 ['日涨跌幅','C228/C227-1','与上一交易日比较'],
 ['冷区上界',null,'不含边界'],['热区下界',null,'不含边界'],['转温反弹门槛',null,'不含边界']
];
measures.forEach(([label,f,desc],i)=>{val(temp,'E'+(9+i),label); if(f)formula(temp,'F'+(9+i),f);note(temp,'G'+(9+i),desc);});
val(temp,'F16',t[p.index.prior]);font(temp,'F16',blue);
temp.getRange('F19:F21').values=[[0.2],[0.9],[0.2]];
temp.getRange('F19:F21').format.fill=warn; font(temp,'F19:F21',blue);
block(temp,'E17:G17','#DCF3F1',teal);
num(temp,'F9:F12','#,##0.0000');
num(temp,'F13:F15 F18:F21','0.0000%');

configure(rules,'规则核对','白马冷热切换    /    筛选门槛与核对结果',[26,18,18,18,18,18,48],39);
banner(rules,'蓝字为快照输入，浅黄色为策略门槛，绿字表示跨表引用。PB 和现金流入比均为倍数，百分比指标按百分点输入。','H');
note(rules,'B6','扣非归母净利润和经营现金流入均须为正。流入比为单季经营现金流入除以同季扣非归母净利润。');
rules.getRange('B8:F8').values=[['财务门槛','冷','温','热','本次采用']];
block(rules,'B8:F8',ink,'#FFFFFF');
rules.getRange('B9:E13').values=[
  ['经营现金流入比大于',2,1,0.5],['单季 ROE 大于',1.5,2,3],['净利润同比大于',-15,0,20],
  ['采用 PB 的条件','0 < PB < 1','0 < PB < 1','PB > 3'],['PB 口径','两位小数','原值','原值']
];
rules.getRange('C9:E11').format.fill=warn;
font(rules,'C9:E13',blue);
num(rules,'C10:F11','0.0"%"');
for (let i=9;i<=13;i++) formula(rules,'F'+i,'IF($C$15="冷",C'+i+',IF($C$15="温",D'+i+',IF($C$15="热",E'+i+',"待核验")))');
block(rules,'F9:F13','#DBF4ED',teal);
rules.getRange('B15:B18').values=[['复算温度'],['计算日'],['最低报告期'],['冻结时的温度']];
formula(rules,'C15',"'指数温度'!F17");
font(rules,'C15',green,true);
rules.getRange('C16:C18').values=[[dateNumber(date)],[dateNumber(p.minimum_period)],[t[p.index.regime]]];
num(rules,'C16:C17','yyyy-mm-dd'); font(rules,'C16:C18',blue);
note(rules,'D15','冷、温按单季 ROA 除以采用 PB 评分，热按单季 ROA 评分。');
note(rules,'D16','只使用公告日不晚于计算日、公告日不早于报告期的完整记录。');
note(rules,'D17','冷市 PB 用策略的两位小数。临界值按「财务计算」AA、AB 列保存的原始结果核对。');
note(rules,'D18','按得分降序，同分时按证券代码升序。修改数据后请核对下表。');
rules.getRange('B20:E20').values=[['数量核对','冻结值','复算值','核对结果']];
block(rules,'B20:E20',ink,'#FFFFFF');
const checks=[
 ['指数成分',p.rows.length,"COUNTA('成分核对'!B9:B308)"],
 ['主板基础池',base.length,"COUNTIF('成分核对'!I9:I308,\"保留\")"],
 ['基础剔除',p.counts.excluded || 0,"COUNTIF('成分核对'!I9:I308,\"剔除\")"],
 ['行情待核验',p.counts.unknown || 0,"COUNTIF('成分核对'!I9:I308,\"待核验\")"],
 ['财务完整',p.counts.complete,"COUNTIF('财务计算'!N9:N"+end+",\"完整\")"],
 ['财务待核验',p.counts.missing || 0,"COUNTIF('财务计算'!U9:U"+end+",\"财务待核验\")"],
 ['条件未通过',p.counts.rejected || 0,"COUNTIF('财务计算'!U9:U"+end+",\"条件未通过\")"],
 ['进入排名',winners.length,"COUNT('财务计算'!V9:V"+end+")"],
 ['指数收盘天数',220,"COUNT('指数温度'!C9:C228)"],
 ['复算名次差异',0,"COUNTIF('财务计算'!Z9:Z"+end+",\"变化\")"]
];
checks.forEach(([label,count,f],k)=>{
  const i=k+21;
  val(rules,'B'+i,label);val(rules,'C'+i,count);formula(rules,'D'+i,f);formula(rules,'E'+i,'IF(C'+i+'=D'+i+',"一致","复核")');
});
font(rules,'C21:C30',blue);font(rules,'D21:D30',green);
mark(rules,'E21:E30','=$E21="复核"',warn,amber);
block(rules,'B32:H32',p.complete_for_delivery?pale:warn, p.complete_for_delivery?ink:amber);
val(rules,'B32',caution);
const sourceRows = [['运行编号',p.run_id],['冻结数据编号',p.dataset_key||'无'],['策略 SHA-256',p.strategy_sha256],
  ['底稿 SHA-256',p.digest],['数据来源','本机 QMT 冻结行情和财务、历史成分与风险标记。简称来自本机行情服务。'],
  ['计算版本','白马冷热切换 v'+p.revision_number+'    '+p.revision_id]];
sourceRows.forEach(([label,value],i)=>{val(rules,'B'+(33+i),label);note(rules,'C'+(33+i),value);});

configure(fin,'财务计算','财务计算    /    逐项核验、门槛、评分和名次     ' + date,
  [16,17,16,16,15,15,15,17,23,23,15,15,14,13,14,14,14,13,14,18,15,12,18,14,14,17,17],end);
banner(fin,'每只基础股占一行。缺少任何一项或公告日期不合规时不评分，留空的财务值不按零计算。','Z');
note(fin,'B6','ROA、ROE 与同比按百分点使用。利润和流入均为单季金额。冷市 PB 恰在舍入临界值时保留原策略的二进制舍入结果。');
headers(fin,['代码','名称','报告期','公告日','原始 PB','单季 ROA','单季 ROE','净利润同比','扣非归母净利润 / 元','经营现金流入 / 元','采用 PB','流入比','数据校验','PB 条件','利润条件','流入条件','流入比条件','ROE 条件','同比条件','复算结果','得分','排名','原始结论','原名次','名次核对','临界原始 PB','临界采用 PB'],'Financials',end,'AB');
fin.getRange('B9:K'+end).values = base.map(r=>{const f=r.facts; return [r.symbol,safe(r.name),dateNumber(f.report_period),
  dateNumber(f.publication_date),f.pb_mrq,f.quarterly_roa,f.quarterly_roe,f.quarterly_profit_growth,
  f.quarterly_adjusted_profit,f.quarterly_operating_inflow];});
fin.getRange('X9:Y'+end).values = base.map(r=>[stage[r.status],r.rank]);
// Excel converts inputs to 15 significant decimal digits. For a PB exactly
// at a binary rounding boundary, keep both operands from the frozen model.
// Editing the raw PB invalidates the exception and restores the regular formula.
fin.getRange('AA9:AB'+end).values = base.map(r=>{
  const raw = r.facts.pb_mrq;
  return p.rules.pb_rounded && r.pb_used!==null && Math.abs(raw*100-Math.floor(raw*100)-0.5)<1e-9
    ? [raw,r.pb_used] : [null,null];
});
font(fin,'AA9:AB'+end,blue);
num(fin,'AA9:AB'+end,fmt6);
const gate=test=>'IF(N~<>"完整","",IF('+test+',"通过","未过"))';
writeFormulas(fin,'L9:W'+end,[
  'IF(N~<>"完整","",IF(\'规则核对\'!$C$15="冷",IF(AND(COUNT(AA~:AB~)=2,F~=AA~),AB~,IF(MOD(F~*100,1)=0.5,2*ROUND(F~*50,0)/100,ROUND(F~,2))),F~))',
  'IF(OR(N~<>"完整",J~<=0),"",K~/J~)',
  'IF(COUNT(D~:K~)<>8,"缺项",IF(AND(D~>=\'规则核对\'!$C$17,D~<=E~,E~<=\'规则核对\'!$C$16),"完整","日期异常"))',
  gate('IF(\'规则核对\'!$C$15="热",L~>3,AND(L~>0,L~<1))'),
  gate('J~>0'),gate('K~>0'),
  'IF(OR(N~<>"完整",J~<=0),"",IF(M~>\'规则核对\'!$F$9,"通过","未过"))',
  gate('H~>\'规则核对\'!$F$10'),gate('I~>\'规则核对\'!$F$11'),
  'IF(N~<>"完整","财务待核验",IF(\'规则核对\'!$C$15="待核验","温度待核验",IF(COUNTIF(O~:T~,"通过")=6,"入选","条件未通过")))',
  'IF(U~="入选",IF(\'规则核对\'!$C$15="热",G~,G~/L~),"")',
  'IF(U~="入选",RANK(V~,$V$9:$V$§,0)+COUNTIFS($V$9:$V$§,V~,$B$9:$B$§,"<"&B~,$U$9:$U$§,"入选"),"")'
]);
writeFormulas(fin,'Z9:Z'+end,['IF(AND(U~=X~,IF(U~="入选",W~=Y~,COUNT(Y~)=0)),"一致","变化")']);
font(fin,'B9:K'+end,blue);
font(fin,'X9:Y'+end,blue);
num(fin,'D9:E'+end,'yyyy-mm-dd');
num(fin,'F9:F'+end+' L9:M'+end+' V9:V'+end,fmt6);
num(fin,'G9:I'+end,pct);num(fin,'J9:K'+end,fmtMoney);
mark(fin,'O9:T'+end,'=O9="未过"','#FEF1EA','#AA3418');
mark(fin,'U9:W'+end,'=$U9="入选"','#DBF4ED',teal);
mark(fin,'B9:N'+end,'=$U9="财务待核验"',warn,amber);
mark(fin,'Z9:Z'+end,'=$Z9="变化"',warn,amber);

configure(ranks,'入选排名','入选排名    /    '+when,[11,16,17,15,14,15,15,14,15,16,16,18,14],end);
banner(ranks,caution + '  前五为评分目标，已持有的第六名可在调仓时保留。','N',5,!p.complete_for_delivery);
note(ranks,'B6','冷、温按单季 ROA 除以采用 PB 排名，热按单季 ROA 排名。同分时证券代码靠前者优先。');
headers(ranks,['排名','证券代码','证券简称','得分','采用 PB','单季 ROA','单季 ROE','流入比','净利润同比','收盘价 / 元','模拟持有 / 股','排名区间','财务行序'],'Ranking',end,'N',false);
const fromFin=col=>'IF(B~="","",INDEX(\'财务计算\'!$'+col+'$9:$'+col+'$§,N~))';
writeFormulas(ranks,'B9:N'+end,[
  'IF(ROW()-8<=\'规则核对\'!$D$28,ROW()-8,"")',
  ...['B','C','V','L','G','H','M','I'].map(fromFin),
  'IF(B~="","",INDEX(\'基础名单\'!$H$9:$H$§,MATCH(C~,\'基础名单\'!$C$9:$C$§,0)))',
  'IF(B~="","",INDEX(\'基础名单\'!$J$9:$J$§,MATCH(C~,\'基础名单\'!$C$9:$C$§,0)))',
  'IF(B~="","",IF(B~<=5,"评分前五",IF(B~=6,"第六名","其余入选")))',
  'IF(B~="","",MATCH(B~,\'财务计算\'!$W$9:$W$§,0))'
]);
font(ranks,'C9:L'+end,green);
font(ranks,'N9:N'+end,muted);
num(ranks,'E9:F'+end+' I9:I'+end,fmt6);
num(ranks,'G9:H'+end+' J9:J'+end,pct);
num(ranks,'K9:K'+end,fmtMoney);num(ranks,'L9:L'+end,fmtN);
mark(ranks,'B9:M'+end,'=AND($B9<>"",$B9<=5)','#DEF4EF',teal);
mark(ranks,'B9:M'+end,'=$B9=6',pale,ink);

configure(held,'模拟持仓','模拟持仓    /    对照当天评分     '+date,[17,18,18,17,19,19,21],Math.max(24,p.holdings.length+18));
banner(held,'模拟仓和评分目标分列。原持仓可能已经退出指数，也可能未通过本期条件。','H');
note(held,'B6','最近调仓日 '+p.last_rebalance.date+'    当次财务覆盖 '+p.last_rebalance.complete+' / '+p.last_rebalance.pool+
  '    下一交易日 '+(p.next_session||'未核验')+'    下一月初调仓日 '+(p.next_rebalance_date||'未核验'));
const lastHold=8+p.holdings.length;
headers(held,['代码','简称','持有股数','估值 / 元','市值 / 元','当日排名','当日筛选结果'],'Positions',lastHold,'H',false);
if (lastHold>8) {
  held.getRange('B9:E'+lastHold).values=p.holdings.map(r=>[r.symbol,safe(r.name),r.shares,r.price]);
  writeFormulas(held,'F9:H'+lastHold,['D~*E~',
    'IF(H~="入选",INDEX(\'基础名单\'!$L$9:$L$§,MATCH(B~,\'基础名单\'!$C$9:$C$§,0)),"")',
    'IF(COUNTIF(\'基础名单\'!$C$9:$C$§,B~)>0,INDEX(\'基础名单\'!$K$9:$K$§,MATCH(B~,\'基础名单\'!$C$9:$C$§,0)),IF(COUNTIF(\'成分核对\'!$B$9:$B$308,B~)>0,"未进基础池","指数以外"))'
  ],p.holdings.length);
  font(held,'B9:E'+lastHold,blue);font(held,'G9:H'+lastHold,green);
  num(held,'D9:D'+lastHold,fmtN);num(held,'E9:F'+lastHold,fmtMoney);
} else val(held,'B9','当前模拟仓为空');
banner(held,caution,'H',lastHold+3,!p.complete_for_delivery);
p.blockers.forEach((b,i)=>note(held,'B'+(lastHold+4+i),b));

for(const [s,cols] of [
  [list,['B9:B'+end,'F9:G'+end,'K9:L'+end]],
  [members,['D9:F308','I9:J308']],
  [fin,['N9:U'+end,'W9:Z'+end]],
  [ranks,['B9:B'+end,'M9:M'+end]],
  [rules,['B8:F8','B20:E20','C15:C18','E21:E30']],
  [held,['G9:H'+Math.max(lastHold,9)]],
  [temp,['F9:F21']]
]) for(const addr of cols) s.getRange(addr).format.horizontalAlignment='center';
await wb.recalculate();
function check(result){
  const get=(sheet,addr)=>result.worksheets.getItem(sheet).getRange(addr).values;
  const eq=(got,expected,label)=>assert.ok(got===expected, label+' expected '+expected+' got '+JSON.stringify(got));
  eq(get('指数温度','F17')[0][0], t[p.index.regime], 'temperature');
  const audit=get('规则核对','D21:D30');
  const calc=get('财务计算','U9:W'+end);
  const valuation=get('财务计算','L9:L'+end);
  const ranking=get('入选排名','B9:E'+end);
  if(verify) console.log('checks',audit.flat(),'first rank',ranking[0], 'fin',calc[0]);
  checks.forEach((r,i)=>eq(audit[i][0],r[1],r[0]));
  base.forEach((r,i)=>{
    eq(calc[i][0],stage[r.status],r.symbol+' status');
    if (r.pb_used!==null) assert.ok(Math.abs(valuation[i][0]-r.pb_used)<1e-9,'PB '+r.symbol);
    if(r.rank) eq(calc[i][2],r.rank,r.symbol+' rank');
  });
  winners.forEach((r,i)=>{
    eq(ranking[i][1],r.symbol,'ranking '+(i+1));
    assert.ok(Math.abs(ranking[i][3]-r.score) < 1e-8,'score '+r.symbol);
  });
  if(winners.length < base.length) assert.ok(!ranking[winners.length][1]);
}
check(wb);
await fs.mkdir(path.dirname(target),{recursive:true});
const out = await SpreadsheetFile.exportXlsx(wb);
await out.save(target);
if(verify) {
  const reopened=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
  await reopened.recalculate();
  check(reopened);
  const view=path.join(path.dirname(target),'..','..','previews');
  await fs.mkdir(view,{recursive:true});
  for(const [name,address] of [['基础名单','A1:L18'],['入选排名','A1:K28'],['成分核对','A1:K16'],
    ['指数温度','A1:G22'],['财务计算','A1:K16'],['规则核对','A1:H38'],['模拟持仓','A1:H20']]){
    const blob=await reopened.render({sheetName:name,range:address,scale:1.05,format:'png'});
    await fs.writeFile(path.join(view,name+'.png'),new Uint8Array(await blob.arrayBuffer()));
  }
  console.log((await reopened.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!',options:{useRegex:true,maxResults:8},maxChars:900})).ndjson);
  if(winners.length){
    const i=base.findIndex(r=>r.rank===1)+9;
    const f=reopened.worksheets.getItem('财务计算');
    val(f,'J'+i,0);
    await reopened.recalculate();
    assert.equal(f.getRange('U'+i).values[0][0],'条件未通过');
    assert.equal(reopened.worksheets.getItem('规则核对').getRange('D28').values[0][0],winners.length-1);
    val(f,'J'+i,null);
    await reopened.recalculate();
    assert.equal(f.getRange('U'+i).values[0][0],'财务待核验');
  }
  console.log('Reopened workbook and recalculated scenarios verified.');
}
