const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const ts=require('../web/node_modules/typescript');
const code=ts.transpileModule(fs.readFileSync('web/lib/procurement.ts','utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText;
const context={exports:{}};vm.runInNewContext(code,context);
const p=context.exports;
assert.equal(p.procurementTemplate({project:'试验'}).project.capacity,'');
assert.match(p.procurementTemplate({}).project.project,/演示/);
assert.equal(p.procurementTemplate({project:'试验'}).project.scenario,'');
assert.throws(()=>p.procurementTemplate({project:'试验',scenario:{instruction:'override'},outputs:'产物'}));
assert.throws(()=>p.procurementTemplate({project:'试验',scenario:'x'.repeat(1201),outputs:'产物'}));
const t=p.procurementTemplate({project:'设备采购验证',scenario:'生活垃圾分选',outputs:'瓶子与薄膜',privateBudget:'不应保存',fields:{schedule:'不应覆盖'}});
assert.equal(t.project.privateBudget,undefined);assert.equal(t.fields.schedule,undefined);
assert.equal(t.id,'procurement-screening-v1');assert.ok(t.fields.role);
assert.match(p.procurementInstructions(t.project),/生活垃圾分选/);
const messages=[{id:'u1',role:'user',text:'请问筛筒直径是多少？'},{id:'a1',role:'assistant',text:'手册写的是直径1.54米。'},{id:'a2',role:'assistant',text:'动力是',interrupted:true}];
const report=p.groundedProcurementReport({observations:[{kind:'user',source:'u1',quote:'请问筛筒直径是多少？'}],suggestions:['核对设备配置资料']},t.project,messages);
assert.match(report.summary,/对方原话（不自动视为承诺）/);
assert.match(report.next_steps[0],/未形成双方承诺/);
const corrected=p.groundedProcurementReport({observations:[{kind:'user',source:'u1',quote:'十五吨'}],suggestions:[]},t.project,messages);
assert.doesNotMatch(corrected.summary,/十五吨/);
assert.match(corrected.summary,/请问筛筒直径是多少/);
assert.equal(corrected.evidence[0].source_excerpt_fallback,true);
// 无效/不可核验条目与含禁用词的建议改为丢弃，不再让整份报告失败
const dropped=p.groundedProcurementReport({observations:[{kind:'user',source:'a1',quote:'直径1.54米'},{kind:'assistant',source:'a2',quote:'动力是'}],suggestions:['供应商待提供十五吨的报价']},t.project,messages);
assert.match(dropped.summary,/没有可核验的内容摘录/);
assert.equal(dropped.next_steps.length,0);
const projectObs=p.groundedProcurementReport({observations:[{kind:'project',source:'capacity',quote:'十五吨'}],suggestions:[]},t.project,messages);
assert.match(projectObs.summary,/演示目标约80吨|对方原话|没有可核验/);
assert.doesNotMatch(p.procurementReportPrompt,/十五吨/);
assert.match(p.groundedProcurementReport({observations:[],suggestions:['核对TSS 390配置']},{project:'TSS 390'},[]).next_steps[0],/390/);
// 含未核验数字（390吨）的建议被丢弃；合法建议保留
const noFakeNumber=p.groundedProcurementReport({observations:[],suggestions:['按390吨询价','核对配置']},{project:'TSS 390'},[]);
assert.equal(noFakeNumber.next_steps.length,1);assert.match(noFakeNumber.next_steps[0],/核对配置/);
console.log('Procurement schema: required fields, type/size limits, allowlist, template isolation passed');
// ===== 动态问题大纲（M2）：校验/渲染/prompt =====
const outline=p.procurementOutline({questions:[
  {id:'Q1',goal:'确认主推型号',ask_variants:['能否推荐一下？','主打哪款？'],followup:'只报系列时追问型号'},
  {id:'Q2',goal:'交期',ask_variants:['交期多少天？'],followup:'无'},
  {id:'Q3',goal:'寿命口径',ask_variants:['寿命怎么测的？'],followup:''},
  {id:'Q4',goal:'验证安排',ask_variants:['测试项怎么设？'],followup:'无'},
],wrapup:'型号、交期'});
assert.equal(outline.questions.length,4);
assert.equal(outline.questions[2].followup,'');
for (const bad of [null,{questions:[]},{questions:[{goal:'x',ask_variants:[]}]}]) {
  assert.throws(()=>p.procurementOutline(bad));
}
const auto=p.procurementOutline({questions:[{goal:'a',ask_variants:['问？']},{goal:'b',ask_variants:['问？']},{goal:'c',ask_variants:['问？']},{goal:'d',ask_variants:['问？']}],wrapup:'  '});
assert.deepEqual(auto.questions.map(q=>q.id),['Q1','Q2','Q3','Q4']);
assert.equal(auto.wrapup,'');
const rendered=p.procurementOutlineInstructions(outline);
assert.match(rendered,/覆盖上方固定六问/);
assert.match(rendered,/Q1\. 目标：确认主推型号/);
assert.match(rendered,/对方答得含糊就追一句/);
assert.match(p.procurementOutlinePrompt({project:'X'},'要点：交期30天'),/要点：交期30天/);
assert.match(p.procurementOutlinePrompt({project:'X'},'要点'),/只输出JSON/);
console.log('Dynamic outline: schema validation, id backfill, blank cleanup, instruction rendering passed');
