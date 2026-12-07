import { request,json,mediaUrl } from './api';
import type { Page } from '../../../shared/workspace/contracts';
export type Summary={id:string;title:string};
export type Channel={provider:string;model:string;defaultSize:string;sizes:{value:string;label:string}[]};
export type Task={id:string;prompt:string;provider:string;model:string;aspect:string;candidate_count:number;completed:number;attempt:number;status:string;message:string;images:string[]};
export type Detail=Summary & {revision:string;references:{id:string;name:string}[];tasks:Page<Task>};
const root='/api/workspace/image-sessions';
const path=(id:string)=>root+'/'+encodeURIComponent(id);
const get=<T>(url:string,options?:RequestInit)=>request(url,data=>data as T,options);
export const sessions={
  channels:()=>get<Channel[]>('/api/workspace/image-session-channels'),
  list:(after='')=>get<Page<Summary>>(root+'?after='+encodeURIComponent(after)),
  create:(title:string)=>get<Summary>(root,json('POST',{title})),
  rename:(id:string,title:string)=>get<void>(path(id),json('PATCH',{title})),
  detail:(id:string,after='')=>get<Detail>(path(id)+'?after='+encodeURIComponent(after)),
  events:(id:string)=>mediaUrl(path(id)+'/events'),
  removeReference:(id:string,image:string)=>get<void>(path(id)+'/references/'+encodeURIComponent(image),{method:'DELETE'}),
  reference:(id:string,file:File)=>get<{id:string}>(path(id)+'/references?'+new URLSearchParams({name:file.name}),{method:'POST',headers:{'Content-Type':file.type},body:file}),
  generate:(id:string,body:object)=>get<{id:string}>(path(id)+'/generate',json('POST',body)),
  command:(id:string,task:Task,cmd:string,charged?:boolean)=>get<void>(path(id)+'/tasks/'+encodeURIComponent(task.id)+'/'+cmd,json('POST',{attempt:task.attempt,charged})),
  content:(id:string,image:string)=>mediaUrl(path(id)+'/images/'+encodeURIComponent(image)+'/content'),
  save:(id:string,image:string)=>get<{archived:boolean}>(path(id)+'/images/'+encodeURIComponent(image)+'/library',{method:'POST'}),
  attach:(id:string,image:string,product_id:string)=>get(path(id)+'/images/'+encodeURIComponent(image)+'/attach',json('POST',{product_id}))
};
