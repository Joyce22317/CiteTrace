import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { execFileSync } from "node:child_process";

const workspaceDir = process.cwd();
const deps = process.env.CITETRACE_RUNTIME_DIR ?? path.join(process.env.USERPROFILE, ".cache/codex-runtimes/codex-primary-runtime/dependencies");
process.env.RUNTIME_NODE_MODULES ??= path.join(deps, "node/node_modules");
const skill = process.env.CITETRACE_PRESENTATION_SKILL ?? path.join(process.env.USERPROFILE, ".codex/plugins/cache/openai-primary-runtime",
  "presentations/26.1130.10127/skills/presentations");
const helpers = path.join(skill, "container_tools");
const { Presentation, PresentationFile } = await import(pathToFileURL(path.join(deps,
  "node/node_modules/@oai/artifact-tool/dist/artifact_tool.mjs")).href);
const { finalizePresentation, makeSpeakerNotesParagraphs } = await import(pathToFileURL(path.join(helpers,
  "artifact_tool_utils.mjs")).href);
const { defineLayoutSlot, fillLayoutSlot } = await import(pathToFileURL(path.join(helpers, "native_layout_slots.mjs")).href);

const data = JSON.parse(await fs.readFile(path.join(workspaceDir, "_build/course-data.json"), "utf8"));
const extra = data.find(x => x.folder === "kai-yu-extension");
const zip = extra.cases.find(c => c.role === "identity" && c.citing.startsWith("ZipVoice"));
const presentation = Presentation.create({slideSize: {width:1280,height:720}});
const family = "Microsoft YaHei";
const palette = {white:"#FFFFFF", paper:"#F5F9FA", navy:"#142E43", teal:"#10665E", gray:"#486477", pale:"#DDECEB",
                 paleBlue:"#CFDEE5"};
const x = 78, w = 1124;
const build = path.join(workspaceDir, "_build");
const notes = (slide, cues, sources) => slide.speakerNotes.text = makeSpeakerNotesParagraphs({cues, sources});
const bodyMaster = presentation.masters.add("Course presentation master");
const bodyLayout = presentation.layouts.add("Research evidence");
bodyLayout.setParentLayoutId(bodyMaster.id);
const titleStyle = {typeface:family, fontSize:"34pt", color:palette.navy, bold:true, insets:{top:0,bottom:0,left:0,right:0}};
const title = defineLayoutSlot(bodyLayout, {name:"Title", type:"title", index:0,
  position:{left:x,top:56,width:w,height:75},style:titleStyle});

function text(slide, value, left, top, width, height, {size=21,color=palette.navy,bold=false,name="Text"}={}) {
  const shape = slide.shapes.add({name,geometry:"textbox",position:{left,top,width,height},
    fill:"none",line:{fill:"none",width:0}});
  shape.text = value;
  shape.text.style = {typeface:family,fontSize:String(size)+"pt",color,bold,
    insets:{top:0,bottom:0,left:0,right:0}};
  return shape;
}

function rect(slide,left,top,width,height,color) {
  return slide.shapes.add({name:"Divider",geometry:"rect",position:{left,top,width,height},
    fill:color,line:{fill:"none",width:0}});
}

function page(heading, subtitle) {
  const slide = presentation.slides.add({layoutId:bodyLayout.id});
  slide.background.fill = palette.paper;
  fillLayoutSlot(slide,title,heading);
  if (subtitle) text(slide,subtitle,x,138,w,60,{color:palette.gray,size:17,name:"Subtitle"});
  return slide;
}

function section(slide, title, content, left, top, width, height=120) {
  text(slide,title,left,top,width,36,{size:18,color:palette.teal,bold:true,name:"Panel heading"});
  text(slide,content,left,top+47,width,height,{size:20});
}

const cover = presentation.slides.add();
cover.background.fill = palette.navy;
rect(cover,0,0,18,720,palette.teal);
text(cover,"自然语言处理课程设计",87,142,1000,52,{size:18,color:palette.paleBlue});
text(cover,"学者引用调研智能体",87,228,1090,115,{size:53,color:palette.white,bold:true,name:"Title"});
text(cover,"用后续论文原文查证方法采用、资源复用与引用者身份",87,360,1090,85,
  {size:23,color:palette.paleBlue,name:"Subtitle"});
text(cover,"2026 年 12 月 11 日",90,541,600,55,{size:15,color:palette.paleBlue});
notes(cover,["从一篇后续论文的引文开始，现场查看它如何使用老师的代表作。"],
  ["课程作业要求及项目实现交接"]);

const overview = page("四位学者使用同一套调查流程","三位授课老师使用独立配置，普林斯顿学者用于检验流程复用");
const labels = ["运行样本","纳入","全文","定位","正向","知名署名"];
const xs = [78,610,725,840,950,1055];
for (let i=0;i<labels.length;i++) text(overview,labels[i],xs[i],234,i===0?300:140,36,
  {size:16,color:palette.teal,bold:true});
for (const [i,r] of data.entries()) {
  const y = 295+i*58;
  rect(overview,x,y-8,w,1,palette.paleBlue);
  text(overview,r.name,x,y,475,40,{size:19});
  for (const [j,key] of ["admitted","fulltext","located","positive","identity_confirmed"].entries()) {
    text(overview,String(r.counts[key]),xs[j+1],y,100,39,{size:21,bold:j===3});
  }
}
text(overview,"每行以纳入的论文配对为分母。俞凯补查独立列出。",x,620,w,44,{size:13,color:palette.gray});
notes(overview,["可下载全文的样本更容易进入核查，所以本表不能推断未抽样论文的引用性质。"],
  data.map(r=>"runs/"+r.folder+"/"+r.report));

const workflow=page("正文和身份共享两级验收","Python Controller 管理任务。模型在现有证据和预算内选择下一步");
section(workflow,"登记直接引文","确认学者身份。按范围筛选代表作，从后续论文的参考文献复核引文方向。",x,222,530);
section(workflow,"正文和身份并行","正文分支定位论文中的引文。身份分支从全部署名作者中选择要查证的对象。",668,222,530);
section(workflow,"程序回查与语义裁决","重开快照核对位置和来源。独立验收模型核对用途、评价和学者归属。",x,432,530);
section(workflow,"缺证返回原任务","按缺口补读、换版、核查身份，或在预算内停止。",668,432,530);
notes(workflow,["回查使用原始快照，模型决策与原文证据分别存储。"],["catalog.py、controller.py、verify.py"]);

const adoption=page("两篇后续论文实际使用 F5-TTS 的方法","俞凯补查样本按同一套规则筛选，原文记录支撑各自的使用范围");
section(adoption,"F5R-TTS 把 F5-TTS 用作骨干",
  "第 2 个 PDF 页面，[7]。\n“F5-TTS [7] is adopted as the backbone for our modifications.”",x,230,535,172);
section(adoption,"ZipVoice 在消融实验中测试细化方案",
  "第 6 个 PDF 页面，[4]。\n测试 ConvNeXt 文本条件细化并报告词错误率，同时比较自己的平均上采样策略。",670,230,530,188);
rect(adoption,x,485,w,2,palette.paleBlue);
text(adoption,zip?"IEEE Fellow Daniel Povey 参与 ZipVoice 署名。采用和实验结果归于论文团队。":
  "ZipVoice 的身份分支已保留公开来源补查记录。",x,513,w,103,{size:20});
notes(adoption,["分别打开两条证据编号。缺少正文时，只能保留直接引文及用途未知。",
  "ZipVoice 先由 Agent 选择核查 Daniel Povey，随后因核查人数限制停止。官方程序册来自独立追加的公开材料。"],
  ["https://arxiv.org/pdf/2504.02407  第 2 页  E-0b9f808544a7e474c842",
   "https://arxiv.org/pdf/2506.13053  第 6 页  E-9ec2da4880b7d0ff5703",
   "https://www.isca-archive.org/interspeech_2023/intro.pdf#page=36  IEEE Fellow 身份材料"]);

const loop=page("FELLE 的并列引用触发扩读","证据驱动决策回放  /  俞凯补充样本");
section(loop,"看到什么","第 2 个 PDF 页面出现 [8, 17, 42]。F5-TTS 与其他方法一起被提及。",x,220,535);
section(loop,"为什么继续读","事件 44 选择扩读同页附近，以核对 FELLE 对 F5-TTS 的归类与用途。",665,220,532);
section(loop,"裁决如何调整","扩读及第 4 页另一个单引支持背景性讨论，复核后保留原文能支撑的表述。",x,448,535);
section(loop,"材料不足时怎么处理","保留直接引文登记，引用用途标为待确认，排除在正向统计之外。",665,448,532);
notes(loop,["放映时用 replay ＋任务编号显示事件 44 到 49。",
  "先读工具的原文短引与位置，再展示下一步理由，最后对照裁决。"],
  ["runs/kai-yu-extension/events.json  事件 44 至 49  任务 T-a8f808184c34a40e152d",
   "https://arxiv.org/pdf/2502.11128  第 2 及第 4 个 PDF 页面"]);

const close=page("复核修正了组引和排名的误标","原始报告、定向复核与官方来源追加均可回放");
section(close,"原始误判","部分组引或指标排名被标为明确赞扬。单独重验目标条目后，把这些结论收窄到原文支持的范围。",x,223,535,153);
section(close,"仍受资料可得性限制","作者聚类、开放全文、PDF 栏序与官方身份信息的缺口会缩小可确认的范围。",665,223,532,153);
rect(close,x,433,w,2,palette.paleBlue);
text(close,"先用证据编号打开原始 PDF，再核对两级裁决和 Agent 动作。",x,477,w,106,{size:22,bold:true});
notes(close,["组员真实姓名、学号和分工请按课程报告的对应位置补齐。"],
  ["output/验收说明.md", "runs/*/original/, runs/*/revisions.json"]);

const draft = path.join(build,"course-demo-draft.pptx");
const candidate = path.join(build,"course-demo-with-fonts.pptx");
const finalPath = path.join(workspaceDir,"output","课堂汇报.pptx");
await (await PresentationFile.exportPptx(presentation)).save(draft);
execFileSync(path.join(deps,"python/python.exe"), [path.join(workspaceDir,"scripts/pptx_fonts.py"), draft,candidate]);
for (const [i,slide] of presentation.slides.items.entries()) {
  const b = await presentation.export({slide,format:"png",scale:1});
  await fs.writeFile(path.join(build,"slide-"+(i+1)+".png"),new Uint8Array(await b.arrayBuffer()));
}
await finalizePresentation({
  workspaceDir, candidatePath:candidate, finalPath,
  pythonExecutable:path.join(deps,"python/python.exe"),
  integrityValidatorPath:path.join(helpers,"inspect_presentation_package_integrity.py"),
  layoutValidatorPath:path.join(helpers,"inspect_presentation_layout_geometry.py"),
  layoutArgs:["--expected-slide-size-emu","12192000,6858000","--validate-bullet-geometry"],
  fontPolicy:{basis:"design",families:[family]},
  verifyArtifactToolImport:true,
  receiptPath:path.join(build,"course-presentation-validation.json"),
});
