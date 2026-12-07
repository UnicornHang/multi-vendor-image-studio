import type { DocumentFields } from './documents.ts';
export const nodeLabels = {
  product_source: '商品资料',
  image_asset: '商品图片',
  creative_brief: '创作要求',
  visual_system: '视觉规范',
  image_prompt: '图像提示词',
  image_generation: '图像生成'
} as const;

export type NodeKind = keyof typeof nodeLabels;
export interface CanvasNode {
  id: string;
  node_type: NodeKind;
  title: string;
  position_x: number;
  position_y: number;
  group_id: string | null;
  bound_asset_id: string | null;
  document?: DocumentFields;
  document_origin?: 'seed'|'authored'|'generated'|'collaborative';
}
const output = {
  product_source: 'product_facts', image_asset: 'image_asset', creative_brief: 'creative_brief',
  visual_system: 'visual_system', image_prompt: 'prompt', image_generation: 'image_asset'
} as const;
type DataType = typeof output[NodeKind];
const roles = { product_facts: 'facts', image_asset: 'reference', creative_brief: 'brief', visual_system: 'visual_guidance', prompt: 'prompt' } as const;
const inputs: Record<NodeKind, readonly DataType[]> = {
  product_source: [], image_asset: [],
  creative_brief: ['product_facts', 'image_asset'], visual_system: ['product_facts', 'image_asset'],
  image_prompt: ['product_facts', 'image_asset', 'creative_brief', 'visual_system'],
  image_generation: ['image_asset', 'visual_system', 'prompt']
};
export interface CanvasEdge {
  id: string;
  source_node_id: string;
  target_node_id: string;
  data_type: DataType;
  role: typeof roles[DataType];
}
export interface CanvasDocument {
  nodes: CanvasNode[];
  edges: CanvasEdge[];
  groups: { id: string; title: string }[];
}
export interface ProductCanvas extends CanvasDocument {
  id: string;
  schema_version: 3;
  revision: number;
  can_undo: boolean;
  can_redo: boolean;
}
export function connectionRule(graph: CanvasDocument, source: CanvasNode, target: CanvasNode) {
  const data_type = output[source.node_type];
  const role = roles[data_type];
  if (source.id === target.id || !inputs[target.node_type].includes(data_type)) return null;
  const incoming = graph.edges.filter(e => e.target_node_id === target.id && e.role === role);
  const multiple = role === 'reference' || (role === 'facts' && target.node_type === 'image_prompt');
  if ((!multiple && incoming.length) || incoming.some(e => e.source_node_id === source.id)) return null;
  const frontier = [target.id];
  const seen = new Set<string>();
  while (frontier.length) {
    const id = frontier.pop()!;
    if (id === source.id) return null;
    if (seen.has(id)) continue;
    seen.add(id);
    for (const edge of graph.edges) if (edge.source_node_id === id) frontier.push(edge.target_node_id);
  }
  return { data_type, role };
}
