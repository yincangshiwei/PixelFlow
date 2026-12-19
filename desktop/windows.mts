export type ViewerItem={id:string,path:string,version:string,index:number,count:number,viewer?:number}
export type ViewerEvent={id:string,viewer:number,action:'edit'|'previous'|'next'}
export type ViewerAction=ViewerEvent['action']|'pin'|'copy'|'save'|'hide'|'close'
export type ViewerLabels=Record<ViewerAction|'unpin'|'fit'|'loading'|'failed'|'hint',string>
export type AuxData=
  | {kind:'confirm',message:string,detail:string,button:string,cancel:string}
  | {kind:'viewer',name:string,labels:ViewerLabels,pinned:boolean,index:number,count:number,
      revision:number,url?:string,width?:number,height?:number,error?:string}
  | {kind:'notice',text:string}
export type AuxHost={
  watch(listener:(data:AuxData)=>void):()=>void
  act(action:ViewerAction|'accept'|'ready',revision?:number):void
  move(dx:number,dy:number,start?:boolean):void
}
