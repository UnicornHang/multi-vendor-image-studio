import {documentSections, type DocumentKind,type DocumentFields,type FieldValue} from '../../../shared/workspace/documents.ts';
import {object,text,WorkspaceError} from './errors.ts';

export function parseFields(kind:DocumentKind,raw:unknown):DocumentFields {
  const fields=documentSections[kind].flatMap(s=>s.fields);
  const input=object(raw,fields.map(f=>f.key)),out:DocumentFields={};
  for(const {key,label,format} of fields) {
    const v=input[key];
    if(v==null || v==='') continue;
    const invalid=()=>new WorkspaceError(400,'invalid_document',label+'的格式无效');
    let value:FieldValue;
    switch(format) {
      case 'text': value=text(v,label,8000,false);break;
      case 'lines':
        if(!Array.isArray(v)||v.length>100)throw invalid();
        value=v.map(s=>text(s,label,2000,false)).filter(Boolean);break;
      case 'percent':
        if(typeof v!=='number'||!Number.isInteger(v)||v<1||v>100)throw invalid();
        value=v;break;
      case 'boolean': if(typeof v!=='boolean')throw invalid();value=v;break;
      case 'picture': if(typeof v!=='string'||!['none','allowed','required'].includes(v))throw invalid();value=v;break;
      case 'palette':
        if(!Array.isArray(v)||v.length>32)throw invalid();
        value=v.map(color=>{
          const c=object(color,['role','value','label']);
          if(typeof c.value!=='string'||!/^#[0-9a-f]{6}$/i.test(c.value))throw invalid();
          return {role:text(c.role??'',label,80,false),value:c.value.toUpperCase(),label:text(c.label??'',label,255,false)};
        });break;
    }
    if(value!=='' && !(Array.isArray(value)&&!value.length))out[key]=value;
  }
  return out;
}
