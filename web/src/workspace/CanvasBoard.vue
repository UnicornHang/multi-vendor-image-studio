<script setup lang="ts">
import { computed,ref } from 'vue';
import type { CanvasNode,ProductCanvas } from '../../../shared/workspace/canvas';
import {nodeLabels} from '../../../shared/workspace/canvas';
const props=defineProps<{doc:ProductCanvas;selected:string;disabled:boolean}>();
const emit=defineEmits<{select:[id:string];move:[id:string,x:number,y:number]}>();
const width=142,height=64;
const drag=ref<{id:string;pointer:number;startX:number;startY:number;x:number;y:number}|null>(null);
const offset=computed(()=>({
  x:32-Math.min(0,...props.doc.nodes.map(n=>n.position_x)),
  y:36-Math.min(0,...props.doc.nodes.map(n=>n.position_y))
}));
function point(n:CanvasNode) {
  const d=drag.value;
  return {x:offset.value.x+n.position_x+(d?.id===n.id?d.x:0),y:offset.value.y+n.position_y+(d?.id===n.id?d.y:0)};
}
const bounds=computed(()=>({
  width:Math.max(480,...props.doc.nodes.map(n=>point(n).x+width+36)),
  height:Math.max(230,...props.doc.nodes.map(n=>point(n).y+height+36))
}));
const lines=computed(()=>{
  const nodes=new Map(props.doc.nodes.map(n=>[n.id,point(n)]));
  return props.doc.edges.map(e=>{
    const a=nodes.get(e.source_node_id)!,b=nodes.get(e.target_node_id)!;
    const dx=b.x-a.x,dy=b.y-a.y;
    const scale=Math.min(width/(2*Math.abs(dx)),height/(2*Math.abs(dy)),0.5);
    return {id:e.id,x:a.x+width/2+dx*scale,y:a.y+height/2+dy*scale,
      length:Math.hypot(dx,dy)*(1-2*scale),angle:Math.atan2(dy,dx)};
  });
});
const regions=computed(()=>props.doc.groups.flatMap(g=>{
  const members=props.doc.nodes.filter(n=>n.group_id===g.id).map(point);
  if (!members.length) return [];
  const left=Math.min(...members.map(p=>p.x))-12,top=Math.min(...members.map(p=>p.y))-26;
  return [{...g,left,top,width:Math.max(...members.map(p=>p.x))+width+12-left,height:Math.max(...members.map(p=>p.y))+height+12-top}];
}));
function begin(e:PointerEvent,n:CanvasNode){
  if(props.disabled || e.button!==0 || drag.value)return;
  emit('select',n.id);
  (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  drag.value={id:n.id,pointer:e.pointerId,startX:e.clientX,startY:e.clientY,x:0,y:0};
}
function moving(e:PointerEvent){
  const d=drag.value;
  if(d && d.pointer===e.pointerId){d.x=Math.round(e.clientX-d.startX);d.y=Math.round(e.clientY-d.startY);}
}
function end(e:PointerEvent,n:CanvasNode){
  const d=drag.value;
  if(!d || d.pointer!==e.pointerId)return;
  moving(e);drag.value=null;
  if(Math.max(Math.abs(d.x),Math.abs(d.y))>=3)emit('move',n.id,n.position_x+d.x,n.position_y+d.y);
}
</script>
<template>
<div class="viewport" aria-label="画布视图" tabindex="0">
  <div class="sheet" :style="{width:bounds.width+'px',height:bounds.height+'px'}">
    <div v-for="g in regions" :key="g.id" class="cluster" :style="{left:g.left+'px',top:g.top+'px',width:g.width+'px',height:g.height+'px'}">{{g.title}}</div>
    <div v-for="e in lines" :key="e.id" class="wire" aria-hidden="true" :style="{left:e.x+'px',top:e.y+'px',width:e.length+'px',transform:'rotate('+e.angle+'rad)'}"></div>
    <button v-for="n in doc.nodes" :key="n.id" class="node" :aria-label="'画布节点 '+n.title" :aria-pressed="n.id===selected"
      :style="{left:point(n).x+'px',top:point(n).y+'px'}" :disabled="disabled"
      @click="emit('select',n.id)" @pointerdown="begin($event,n)" @pointermove="moving" @pointerup="end($event,n)" @pointercancel="drag=null">
      <small>{{nodeLabels[n.node_type]}}</small><strong>{{n.title}}</strong>
    </button>
  </div>
</div>
</template>
<style scoped>
.viewport {overflow:auto;max-width:100%;max-height:420px;border:1px solid var(--line);border-radius:8px}
.sheet {position:relative;min-width:100%;background-image:radial-gradient(#8191a255 1px,transparent 1px);background-size:16px 16px}
.cluster {position:absolute;box-sizing:border-box;border:1px dashed #528f9c;border-radius:10px;background:#56a8aa12;padding:2px 8px;font-size:.8rem;pointer-events:none}
.wire {height:2px;position:absolute;background:#7096a3;transform-origin:0 50%;pointer-events:none}
.wire::after {content:'';position:absolute;right:0;top:-3px;width:6px;height:6px;border-top:2px solid #7096a3;border-right:2px solid #7096a3;transform:rotate(45deg)}
.node {position:absolute;width:142px;height:64px;display:grid;align-content:center;gap:3px;text-align:left;padding:8px 10px;touch-action:none;cursor:grab;
  background:var(--el-bg-color,#fff);color:var(--el-text-color-primary);border:1px solid #8198a0;border-radius:8px}
.node[aria-pressed=true]{outline:2px solid var(--el-color-primary);z-index:1}
.node small,.node strong {overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
</style>
