import {useState} from 'react';
import {Alert, Button, Card, Descriptions, Empty, Input, Space, Table, Tabs, Tag, Typography} from 'antd';
import './reproduction.css';
import KronosResults from './KronosResults';

const pdf = 'https://rdfile.gw.com.cn/new/caihui/rsr/FBTD/2025/2025-10/2025-10-16/4EA838F8E94D8821DDA61CACC31A30D3.pdf';
const official = 'https://github.com/shiyu-coder/Kronos';
const title = '大模型系列（5）：大语言时序模型Kronos的A股择时应用';
const stages = [
  {key:'source', name:'原文与实验口径', evidence:'核对全文、页码、模型版本、样本区间、推理及交易参数，冻结复现协议。'},
  {key:'data', name:'行情与模型准备', evidence:'冻结行情快照、交易日历、复权口径、模型与 tokenizer 权重哈希及上游代码版本。'},
  {key:'baseline', name:'原始模型对照', evidence:'保存逐日预测、随机种子与信号；将预测准确性与策略收益分别评估。'},
  {key:'finetune', name:'微调与滚动推理', evidence:'记录训练截止日、标签成熟日、微调检查点与参数选择过程，隔离后段评估数据。'},
  {key:'account', name:'择时账户验证', evidence:'明确收盘信号的可成交时间，统一费用及滑点，保存仓位、成交和每日净值。'},
  {key:'audit', name:'差异分析与复现报告', evidence:'逐项对照原文与本地结果，披露缺失参数、数据差异、成本敏感性与历史样本限制。'},
];
const protocol = {
  schema_version:1, id:'kronos-a-share-timing', title, source_pdf:pdf, upstream:official,
  status:'source_verified', executed:false, local_results:null,
  research_scope:{index:'中证1000', horizon_sessions:5, variants:['原始预训练模型','微调模型','滚动微调与推理参数调整']},
  source_access:'原始22页PDF已下载并核对第11/14/15/16页，真实运行状态与产物以本地结果区为准。',
  unresolved:['原文模型与 tokenizer 精确版本及随机种子','历史中证1000成分股与退市股票覆盖','2010—2024年成分股训练/验证价量数据及复权口径','平仓具体时点、费用、滑点及基准收益口径'],
  stages,
};
function downloadProtocol(){
  const url=URL.createObjectURL(new Blob([JSON.stringify(protocol,null,2)],{type:'application/json;charset=utf-8'}));
  const a=document.createElement('a');a.href=url;a.download='kronos-reproduction-protocol.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
export default function ReportReproduction(){
  const [query,setQuery]=useState('');
  const matches= `${title} Kronos 中金公司 中证1000`.toLowerCase().includes(query.trim().toLowerCase());
  return <section className="reproduction-column" aria-label="研报复现专栏">
    <div className="reproduction-heading"><div><Typography.Text type="secondary">RESEARCH / REPRODUCTION</Typography.Text><Typography.Title level={2}>研报复现</Typography.Title><p>从原文方法到可核对的预测、交易与账户证据。</p></div><Tag color="blue">Kronos · 本地实验</Tag></div>
    <Input.Search aria-label="搜索复现专题" placeholder="搜索研报、模型或研究标的" value={query} onChange={e=>setQuery(e.target.value)} allowClear style={{maxWidth:460,marginBottom:20}}/>
    {!matches?<Empty description="没有匹配的复现专题"/>:<Card>
      <Space wrap><Tag>中金公司 · 量化策略</Tag><Tag>金融时序基础模型</Tag><Tag color="orange">原文已核对 · 实验结果见下方</Tag></Space>
      <Typography.Title level={3}>{title}</Typography.Title>
      <p>围绕中证1000未来5个交易日价格预测与择时，比较原始模型、微调模型和滚动调整方案。原始22页PDF已获取，实验参数已按第11、14、15、16页核对。</p>
      <Space wrap><Button href="/api/v2/report-reproduction/kronos/source" target="_blank" rel="noopener noreferrer">下载已获取的完整研报 PDF</Button><Button href={official} target="_blank" rel="noopener noreferrer">Kronos 官方项目</Button><Button onClick={downloadProtocol}>导出方法索引 JSON</Button></Space>
      <Alert style={{marginTop:20}} showIcon type="info" message="原文与本地实验分别留存，可下载核对" description="研报方法：400日回看、5日预测、T=0.6、top_p=0.9、10条采样；预测涨幅超过0.5%时次日开盘做多，固定持有5个交易日。真实运行进度、预测和账户产物见下方。"/>
      <KronosResults/><Tabs items={[
        {key:'method',label:'方法与范围',children:<>
          <Descriptions bordered column={1} size="small" items={[
            {key:'target',label:'研究对象',children:'中证1000 · 日频 · 未来5个交易日预测'},
            {key:'model',label:'模型机制',children:'Kronos 将 K 线编码为离散 token，再由自回归模型预测后续序列。开源项目提供预训练推理与微调示例。'},
            {key:'compare',label:'对照设计',children:'原始预训练 → 微调 → 滚动微调/推理调整；同一数据与交易成本口径。基础版与未微调滚动搜参使用实际输出；成分股微调的数据缺口单独披露。'},
            {key:'provenance',label:'来源核对',children:<span>已下载并核对原始22页PDF；<a href="https://www.scribd.com/document/958498186/3-大模型系列-5-大语言时序模型Kronos的A股择时应用" target="_blank" rel="noopener noreferrer">同名研报公开文本</a>仅作为备用阅读入口。</span>},
          ]}/>
          <Typography.Title level={4}>待核对参数</Typography.Title><ul>{protocol.unresolved.map(item=><li key={item}>{item}</li>)}</ul>
        </>},
        {key:'workflow',label:'复现流程',children:<Table rowKey="key" pagination={false} dataSource={stages} scroll={{x:640}} columns={[{title:'环节',dataIndex:'name',width:190},{title:'所需证据',dataIndex:'evidence'},{title:'状态',width:120,render:()=> <Tag>以本地结果为准</Tag>}]}/>},

      ]}/>
    </Card>}
  </section>;
}
