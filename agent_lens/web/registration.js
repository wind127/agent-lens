'use strict';

/* Build only the declaration for a future prompt. Never infer evidence from the open log. */
const Registration = (() => {
  const kinds = {
    code:[], writing:['citation'], experiment:[], analysis:['question','value'],
    literature:['source','claim'], office:['delivery','format'], other:['custom'],
  };
  const fields = {
    citation:[], custom:[], question:['data_scope','method','output_kind'],
    value:['reference_id','reference','unit','abs_tol'],
    source:['database','topic','filters','window','cutoff'], claim:[],
    delivery:['template'], format:['template','rule_type'],
  };
  const common = ['id','artifact','scope','criterion'];
  const protocol = ['dataset_revision','parameters','environment','randomness','metric','unit','target','abs_tol','repetitions'];
  const metrics = ['activity_ms','candidate_calls','tokens','cost'];
  const rules = ['required_field','table','layout','export'];
  const numbers = ['target','abs_tol','reference','repetitions'];

  function invalid(field, reason='required', row=null) {
    throw Object.assign(new Error(reason), {field, row});
  }

  function read(field, raw, row=null) {
    const value = typeof raw==='string' ? raw.trim() : '';
    if (!value || /^(unknown|n\/a|redacted|\[redacted\]|<redacted>|未知|已脱敏)$/i.test(value)
        || /[^\p{L}\p{M}\p{N}\p{P}\p{S} ]/u.test(value)) invalid(field,'required',row);
    if (field==='rule_type' && !rules.includes(value)) invalid(field,'required',row);
    if (!numbers.includes(field)) return value;
    const n = Number(value);
    if (field==='repetitions') {
      if (!/^\d+$/.test(value) || !Number.isSafeInteger(n) || n<1) invalid(field,'integer',row);
    } else if (!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(value)
        || !Number.isFinite(n) || (!n && /[1-9]/.test(value.split(/e/i)[0]))) invalid(field,'number',row);
    if (/^[+-]?\d+$/.test(value) && !Number.isSafeInteger(n) && BigInt(value)!==BigInt(n)) {
      invalid(field,'precision',row);
    }
    if (field==='abs_tol' && n<0) invalid(field,'negative',row);
    return n;
  }

  function build(input) {
    const {scenario, primary_metric, requirements=[]} = input;
    if (typeof scenario!=='string' || !Object.hasOwn(kinds,scenario)) invalid('scenario');
    if (!metrics.includes(primary_metric)) invalid('primary_metric');
    const methods = [scenario==='other' ? 'custom' : scenario];
    const spec = {scenarios:[scenario], profiles:{[scenario]:methods}, primary_metric};
    if (scenario!=='code') spec.input_revision = read('input_revision',input.input_revision);
    if (scenario==='code' && input.tests?.trim()) {
      const ids = input.tests.split(/\r?\n/).filter(line=>line.trim()).map(line=>read('tests',line));
      if (new Set(ids).size!==ids.length) invalid('tests','duplicate');
      spec.test_ids = ids;
    }
    if (scenario==='experiment') {
      spec.protocol = Object.fromEntries(protocol.map(key=>[key,read(key,input.protocol?.[key])]));
    }
    if (!Array.isArray(requirements) || kinds[scenario].some(k=>!requirements.some(r=>r?.kind===k))) {
      invalid('requirements');
    }
    const ids = new Set(), templates = new Map();
    if (requirements.length) spec.requirements = requirements.map((item,index)=>{
      const kind = item?.kind;
      if (kind!=='custom' && !kinds[scenario].includes(kind)) invalid('requirements');
      if (kind==='custom' && !methods.includes('custom')) methods.push('custom');
      const req = {kind, scenario};
      for (const key of [...common,...fields[kind]]) req[key] = read(key,item[key],index);
      if (ids.has(req.id)) invalid('id','duplicate',index);
      ids.add(req.id);
      if (kind==='delivery') {
        if (templates.has(req.artifact) && templates.get(req.artifact)!==req.template) invalid('template','template',index);
        templates.set(req.artifact,req.template);
      }
      return req;
    });
    spec.requirements?.forEach((req,index)=>{
      if (req.kind==='format' && templates.get(req.artifact)!==req.template) invalid('template','template',index);
    });
    return {metadata:{evaluation:spec}};
  }

  function declaration(input) {
    const preview = JSON.stringify(build(input),null,2)+'\n';
    return {preview, blob:new Blob([preview],{type:'application/json'})};
  }

  const titles = {
    scenario:['Scenario','场景'], primary_metric:['Primary metric','主指标'],
    input_revision:['Starting material revision','起始材料版本'], tests:['Required test IDs · one per line, optional','必测用例 ID · 每行一个，可选'],
    dataset_revision:['Dataset revision','数据集版本'], parameters:['Parameters','实验参数'],
    environment:['Environment','运行环境'], randomness:['Seed or randomness policy','随机种子或随机性策略'],
    metric:['Measured quantity','测量指标'], unit:['Unit','单位'], target:['Target value','目标值'],
    abs_tol:['Absolute tolerance','绝对容差'], repetitions:['Repetitions','重复次数'],
    citation:['Citation','引文'], question:['Question','分析问题'], value:['Reference check','数值核对'],
    source:['Search source','检索来源'], claim:['Claim','论点'], delivery:['Deliverable','交付项'],
    format:['Format check','格式核对'], custom:['Custom check','自定义核查项'],
    id:['Check ID','核查项 ID'], artifact:['Artifact','产物'], scope:['Scope','核查范围'], criterion:['Acceptance criterion','验收标准'],
    data_scope:['Data scope','数据范围'], method:['Method','分析方法'], output_kind:['Output type','产物类型'],
    reference_id:['Reference ID','参照标识'], reference:['Reference value','参照值'], database:['Database','数据库'],
    topic:['Topic','主题'], filters:['Filters','筛选条件'], window:['Search period','检索时段'], cutoff:['Cutoff date','截止日期'],
    template:['Template and version','模板及版本'], rule_type:['Rule type','规则类型'],
    required_field:['Required field','必填字段'], table:['Table','表格'], layout:['Layout','排版'], export:['Export','导出'],
  };
  const caption = key => dual(...titles[key]);
  const guidance = {
    code:['Record code_start separately in the request metadata. Collect test results and coverage during the run.',
      '在请求的 metadata 中另记 code_start。运行时采集测试结果和覆盖率。'],
    writing:['Add one check per citation. Verify support against the source after writing.',
      '每条引文单列一项，写完后再依据来源核对是否支持原文。'],
    experiment:['Fix the protocol now. Record a unique run ID and one measured result for each repetition.',
      '先固定实验协议。运行时每次重复都需记录独立编号和一个实测值。'],
    analysis:['Define both the question and the independent reference used to check the answer.',
      '分别填写分析问题和用于核对答案的独立参照。'],
    literature:['Define the search scope and the claims to check. Keep search records during the run.',
      '分别登记检索范围和待核实的论点。运行时保留检索记录。'],
    office:['Use the same artifact and template version for a delivery and its format checks.',
      '交付项和对应的格式核对须使用相同的产物名称和模板版本。'],
    other:['Add each required check. Custom checklists have no scenario-specific metrics.',
      '逐项登记必查内容。仅自定义清单没有场景专属指标。'],
  };
  const errors = {
    required:['Enter a specific value without placeholders or control characters.','请填写具体内容，去掉占位词或控制字符。'],
    integer:['Enter a positive integer.','请填写正整数。'], number:['Enter a finite number.','请填写有限数值。'],
    precision:['This integer would be rounded. Rescale the measurement.','该整数会被舍入，请换算单位以缩小数值。'],
    negative:['Tolerance must be zero or greater.','容差不能小于零。'], duplicate:['IDs must be unique.','编号不能重复。'],
    template:['Match the artifact and template to its delivery.','请核对交付项和格式项的产物名称及模板版本。'],
  };

  // Per-view drafts stay outside any request body or persistent browser storage.
  const drafts = new WeakMap();

  function panel(state) {
    const draft = drafts.get(state) || {scenario:'code',primary_metric:'activity_ms',byScenario:{}};
    drafts.set(state,draft);
    const box = el('details','ledger-group');
    box.id = 'registration';
    box.open = Boolean(draft.open);
    box.ontoggle = ()=>{ draft.open = box.open; };
    const intro = el('p','muted',dual(
      'Prepare checks before a run. This form stays in this tab. Only Download saves a file.',
      '在运行前约定验收标准。内容只在当前标签页中处理，点击下载才会保存文件。'));
    const options = el('div','registration-grid'), body = el('div'), actions = el('div','model-actions');
    const error = el('p');
    error.id = 'registration-error';
    error.setAttribute('role','alert');
    const preview = el('textarea');
    preview.id = 'registration-preview';
    preview.readOnly = true;
    label(preview,dual('Declaration preview','声明预览'));
    const next = el('p','muted',dual(
      'Merge metadata.evaluation into the first user request in both runs. Keep the actual conditions and final evidence separate.',
      '将 metadata.evaluation 合并到两次运行的首条用户请求。实际运行条件和最终证据另行记录。'));
    const generate = button('primary',generateFile,dual('Generate declaration','生成验收声明'));
    generate.id = 'registration-generate';
    const download = button('quiet',save,dual('Download JSON','下载 JSON'));
    download.id = 'registration-download';
    actions.append(generate,download);
    box.append(el('summary','',dual('Plan task acceptance','登记任务验收标准')),intro,options,body,error,actions,preview,next);

    function clear() {
      draft.file = null;
      error.textContent = '';
      const invalid = box.querySelector('[aria-invalid]');
      invalid?.removeAttribute('aria-invalid');
      invalid?.removeAttribute('aria-describedby');
      show();
    }
    function show() {
      preview.value = draft.file?.preview || '';
      preview.hidden = next.hidden = download.disabled = !draft.file;
    }
    function save() {
      if (!draft.file) return;
      const link = el('a');
      link.href = URL.createObjectURL(draft.file.blob);
      link.download = 'evaluation.json';
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),1000);
    }
    function generateFile() {
      clear();
      try {
        draft.file = declaration({...draft.byScenario[draft.scenario],scenario:draft.scenario,primary_metric:draft.primary_metric});
        show();
        preview.focus();
        preview.select();
      } catch (issue) {
        if (!Object.hasOwn(errors,issue.message)) throw issue;
        const area = issue.row == null ? box : body.querySelectorAll('[data-kind]')[issue.row];
        const control = area?.querySelector('[name="'+issue.field+'"]');
        error.textContent = (titles[issue.field] ? caption(issue.field)+' · ' : '')+dual(...errors[issue.message]);
        if (control) {
          control.setAttribute('aria-invalid','true');
          control.setAttribute('aria-describedby',error.id);
          control.focus();
        }
      }
    }

    function field(grid,model,key,id,choices) {
      const wrap = el('label'), control = el(choices ? 'select' : key==='tests' ? 'textarea' : 'input');
      if (choices) for (const [value,title] of choices) control.append(new Option(title,value));
      if (id) control.id = 'registration-'+id;
      control.name = key;
      control.autocomplete = 'off';
      control.spellcheck = false;
      if (key==='tests') control.rows = 3;
      if (key==='repetitions') control.inputMode = 'numeric';
      control.value = model[key] ?? choices?.[0][0] ?? '';
      if (choices) model[key] = control.value;
      const change = ()=>{
        model[key] = control.value;
        clear();
        if (key==='scenario') render();
      };
      if (choices) control.onchange = change;
      else control.oninput = change;
      wrap.append(el('span','',caption(key)),control);
      grid.append(wrap);
    }
    field(options,draft,'scenario','scenario',Object.keys(kinds).map(k=>
      [k,k==='other' ? dual('Custom checklist','自定义清单') : Retest.scenarios([k])]));
    field(options,draft,'primary_metric','metric',metrics.map(k=>[k,Retest.primary(k)]));

    function render() {
      const scenario = draft.scenario;
      const mandatory = kinds[scenario];
      const data = draft.byScenario[scenario] ||= {protocol:{},requirements:mandatory.map(kind=>({kind}))};
      body.replaceChildren(el('p','muted',dual(...guidance[scenario])));
      if (scenario==='code') field(body,data,'tests','tests');
      else field(body,data,'input_revision','revision');
      if (scenario==='experiment') {
        const grid = el('div','registration-grid');
        for (const key of protocol) field(grid,data.protocol,key);
        body.append(grid);
      }
      data.requirements.forEach((item,index)=>{
        const row = el('fieldset'), grid = el('div','registration-grid');
        row.dataset.kind = item.kind;
        row.append(el('legend','',caption(item.kind)+' · '+(index+1)),grid);
        for (const key of [...common,...fields[item.kind]]) {
          field(grid,item,key,null,key==='rule_type' ? rules.map(k=>[k,caption(k)]) : null);
        }
        if (index>=mandatory.length) {
          const remove = button('link registration-remove',()=>{
            data.requirements.splice(index,1);
            clear();
            render();
            body.querySelector('[data-add="'+item.kind+'"]').focus();
          },dual('Remove check','移除此项'));
          row.append(remove);
        }
        body.append(row);
      });
      const add = el('div','registration-add');
      for (const kind of new Set([...mandatory,'custom'])) {
        const control = button('link',()=>{
          data.requirements.push({kind});
          clear();
          render();
          body.querySelector('fieldset:last-of-type input').focus();
        },dual('Add ','添加')+caption(kind));
        control.dataset.add = kind;
        add.append(control);
      }
      body.append(add);
    }
    render();
    show();
    return box;
  }

  return {build,declaration,panel};
})();

if (typeof module !== 'undefined') module.exports = Registration;
