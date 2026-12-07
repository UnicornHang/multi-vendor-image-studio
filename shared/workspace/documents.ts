import type {NodeKind} from './canvas.ts';

export type DocumentKind = 'creative_brief'|'visual_system'|'image_prompt';
export type DraftAction = 'complete'|'rewrite'|'replace';
export type FieldValue = string|string[]|number|boolean|{role:string;value:string;label:string}[];
export type DocumentFields = Record<string,FieldValue>;
type Format = 'text'|'lines'|'percent'|'boolean'|'palette'|'picture';
export interface DocumentField {key:string;label:string;format:Format}
export interface DocumentSection {key:string;label:string;fields:DocumentField[]}
const field=(key:string,label:string,format:Format='text'):DocumentField=>({key,label,format});
const section=(key:string,label:string,...fields:DocumentField[]):DocumentSection=>({key,label,fields});

export const documentSections: Record<DocumentKind,DocumentSection[]> = {
  creative_brief:[
    section('objective','创作目标',field('goal','目标'),field('key_messages','核心信息','lines')),
    section('requirements','必备元素',field('required_elements','必备元素','lines')),
    section('gaps','待确认事实',field('fact_gaps','待确认事实','lines')),
    section('guardrails','禁止事项',field('prohibitions','禁止事项','lines'))
  ],
  visual_system:[
    section('style','风格',field('style','风格词','lines')),
    section('palette','配色',field('colors','色板','palette'))
  ],
  image_prompt:[
    section('objective','设计目标',field('design_goal','设计目标')),
    section('subject','主体保真',field('product_fidelity.requirements','保真要求','lines'),field('product_fidelity.product_present','包含商品','boolean'),field('product_fidelity.complex_structure','复杂结构','boolean'),field('product_fidelity.picture_in_picture','画中画','picture')),
    section('composition','构图',field('composition.layout','布局'),field('composition.viewpoint','视角'),field('composition.product_share_percent','商品占比','percent'),field('content.background','背景')),
    section('visual_style','视觉风格',field('content.focus','焦点','lines'),field('content.selling_points','卖点','lines'),field('content.decorations','装饰','lines'),field('atmosphere.keywords','氛围词','lines'),field('atmosphere.lighting','光照')),
    section('copy','画面文案',field('text.headline','标题'),field('text.subtitle','副标题'),field('text.body','正文'),field('composition.copy_regions','文案区域','lines')),
    section('constraints','约束',field('shared_rules','共享规则','lines'),field('creative_boundary','创意边界','lines'))
  ]
};
export function isDocumentKind(kind:NodeKind):kind is DocumentKind {return Object.hasOwn(documentSections,kind);}
export interface DocumentCandidate {
  id:string;action:DraftAction;fields:DocumentFields;outdated:boolean
}
