import { expect } from '@playwright/test';
import type { Page } from '@playwright/test';

export async function exerciseCanvas(page:Page,productName:string) {
  await page.getByRole('button',{name:'打开手动画布'}).click();
  const board=page.getByRole('region',{name:'手动画布'});
  await board.getByRole('button',{name:'创建空画布'}).click();
  await expect(board.getByRole('status')).toHaveText('画布版本 0');
  const other=await page.context().newPage();
  try {
    await other.goto(page.url());
    await other.getByRole('button',{name:new RegExp(productName)}).click();
    await other.getByRole('button',{name:'打开手动画布'}).click();
    const stale=other.getByRole('region',{name:'手动画布'});
    await expect(stale.getByRole('status')).toHaveText('画布版本 0');
    async function add(kind:string,title:string){
      await board.getByLabel('节点类型').selectOption(kind);
      await board.getByLabel('新节点名称').fill(title);
      await board.getByRole('button',{name:'添加到画布'}).click();
      await expect(board.getByRole('button',{name:'画布节点 '+title})).toBeVisible();
    }
    await add('product_source','资料卡');
    await stale.getByLabel('新节点名称').fill('过期修改');
    await stale.getByRole('button',{name:'添加到画布'}).click();
    await expect(stale.getByRole('alert')).toContainText('其他页面');
    await stale.getByRole('button',{name:'载入最新画布'}).click();
    await expect(stale.getByRole('button',{name:'画布节点 资料卡'})).toBeVisible();
    await expect(stale.getByRole('button',{name:'画布节点 过期修改'})).toHaveCount(0);
    await page.bringToFront();

    await add('image_prompt','提示卡');
    const source=board.getByRole('button',{name:'画布节点 资料卡'});
    await source.click();
    await board.getByLabel('连线目标').selectOption({label:'提示卡'});
    await board.getByRole('button',{name:'连接节点'}).click();
    await expect(board.getByRole('list',{name:'已有连线'})).toContainText('资料卡 → 提示卡');
    await board.getByLabel('画布分组名称').fill('主图方案');
    await board.getByRole('button',{name:'创建分组'}).click();
    await board.getByRole('checkbox',{name:'资料卡'}).check();
    await board.getByRole('checkbox',{name:'提示卡'}).check();
    await board.getByRole('button',{name:'保存分组'}).click();
    await expect(board.getByRole('status')).toHaveText('画布版本 5');

    await source.hover({position:{x:35,y:25}});
    const box=await source.boundingBox();
    if (!box) throw new Error('无法取得节点位置');
    const startX=Math.round(box.x+35),startY=Math.round(box.y+25);
    await page.mouse.move(startX,startY);
    await page.mouse.down();
    await page.mouse.move(startX+45,startY+30,{steps:4});
    await page.mouse.up();
    await expect(board.getByLabel('节点横坐标')).toHaveValue('45');
    await expect(board.getByLabel('节点纵坐标')).toHaveValue('30');
    await board.getByRole('button',{name:'删除所选节点'}).click();
    await expect(source).toHaveCount(0);
    await board.getByRole('button',{name:'撤销画布编辑'}).click();
    await expect(source).toBeVisible();
    await expect(board.getByRole('list',{name:'已有连线'})).toContainText('资料卡 → 提示卡');
    await board.getByRole('button',{name:'重做画布编辑'}).click();
    await expect(source).toHaveCount(0);
    await board.getByRole('button',{name:'撤销画布编辑'}).click();
    await expect(source).toBeVisible();
    await expect(board.getByRole('status')).toHaveText('画布版本 10');
    await board.getByRole('button',{name:'画布节点 提示卡'}).click();
    const editor=board.getByRole('region',{name:'节点文稿'});
    await editor.getByText('设计目标',{exact:true}).first().click();
    await editor.getByRole('textbox',{name:'设计目标',exact:true}).fill('人工确认的目标');
    await editor.getByRole('button',{name:'保存正式文稿'}).click();
    await expect(board.getByRole('status')).toHaveText('画布版本 11');
    await editor.getByLabel('生成方式').selectOption('rewrite');
    await editor.getByRole('button',{name:'生成文稿候选'}).click();
    await expect(editor.getByText('居中构图',{exact:true})).toBeVisible();
    await editor.getByRole('checkbox',{name:'采纳构图',exact:true}).check();
    await editor.getByRole('button',{name:'采纳所选章节'}).click();
    await expect(board.getByRole('status')).toHaveText('画布版本 12');
    await expect(editor.getByRole('textbox',{name:'设计目标',exact:true})).toHaveValue('人工确认的目标');
    await editor.getByRole('button',{name:'生成文稿候选'}).click();
    await expect(editor.getByRole('button',{name:'丢弃候选'})).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  } finally {await other.close();}
  await page.getByRole('button',{name:'收起手动画布'}).click();
}
