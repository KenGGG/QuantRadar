import {Alert,Table} from 'antd';

type Bar={date:string,time?:string,open:number,high:number,low:number,close:number,volume:number,amount:number};
type Preview={count:number,records:Bar[],security:string,parser:{parser:string,sdk_required:boolean}};
export default function OfflinePreview({data}:{data:unknown}){
 if(!data||typeof data!=='object'||!('records' in data))return null;
 const preview=data as Preview;
 return <section style={{marginTop:12}}><Alert type="info" showIcon message="未复权原始数据" description="成交量、成交额保留解析库单位；已发现其与回测接口的单位及精度存在差异，暂不直接用于替换回测数据。"/><p>{preview.security} · {preview.count} 条本地记录 · 无需启动QMT接口服务</p><Table<Bar> rowKey={row=>row.time||row.date} size="small" scroll={{x:850}} pagination={{pageSize:10}} dataSource={preview.records} columns={[{title:'时间',render:(_,row)=>row.time||row.date},{title:'开盘',dataIndex:'open'},{title:'最高',dataIndex:'high'},{title:'最低',dataIndex:'low'},{title:'收盘',dataIndex:'close'},{title:'文件量',dataIndex:'volume'},{title:'文件额',dataIndex:'amount'}]}/><details><summary>解析明细</summary><pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{JSON.stringify(data,null,2)}</pre></details></section>;
}
