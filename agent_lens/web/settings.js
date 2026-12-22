'use strict';

// Settings are held by the local server. The browser never receives a saved key.
window.ModelSettings = (() => {
  const strings = {
    title: ['Model settings', '模型设置'],
    provider: ['AI review provider', '分析模型服务'],
    local: ['Local · Ollama, LM Studio', '本地模型 · Ollama、LM Studio'],
    qwen: ['Qwen · Model Studio', 'Qwen · 通义千问'],
    custom: ['Custom · OpenAI compatible', '自定义 · OpenAI 兼容接口'],
    region: ['Region', '地域'], china: ['China', '中国内地'],
    international: ['International', '国际'], usa: ['US', '美国'],
    workspace: ['Workspace URL', '工作空间地址'],
    url: ['Base URL', '接口地址 · Base URL'],
    remove: ['Remove saved key', '删除已保存的密钥'],
    replace: ['Key on file · Leave blank to keep it', '已配置密钥，留空沿用'],
    removed: ['Key will be removed on save', '保存后删除密钥'],
    optional: ['Optional', '选填'],
    key: ['Enter API key', '请输入 API Key'],
    model: ['Model ID', '模型名称'],
    manual: ['Enter a model ID or fetch models', '手动输入或获取模型列表'],
    list: ['Choose a model', '选择模型'],
    discover: ['Fetch models', '获取模型列表'],
    test: ['Test connection', '测试连接'],
    save: ['Save settings', '保存配置'], saved: ['Settings saved', '配置已保存'],
    cancel: ['Cancel', '取消'],
    remote: ['Cloud · Ask first', '云端需授权'],
    profiles: ['Profile', '模型配置'], profileName: ['Name (optional)', '配置名称（选填）'],
    addProfile: ['+ New profile', '＋ 新建配置'], startup: ['Startup settings', '启动配置'],
    quick: ['Switch model profile', '切换模型配置'], deleteProfile: ['Delete', '删除'],
    deleted: ['Profile deleted', '配置已删除'], deleting: ['Deleting profile…', '正在删除配置…'],
    confirmDelete: ['Delete the selected profile and its saved key from this device?', '确认删除所选配置及该配置保存在本机的密钥？'],
    invalid_profile: ['Check the profile and its name.', '请检查配置及名称。'],
    profile_limit: ['Up to 48 profiles can be saved. Delete an unused profile first.', '可保存 48 套配置，请先删除不用的配置。'],
    storage: ['Save to update and use this profile.', '保存后更新并启用所选配置。'],
    newConnection: ['Saving creates and activates a new profile on this device.', '保存后在本机新增并启用一套配置。'],
    localHint: ['Use a trusted server. Testing sends a fixed message without trace data.',
      '请选择可信的本地服务。测试连接只发送固定消息，不含日志。'],
    cloudHint: ['Testing sends a fixed message without trace data and may incur charges. Each cloud review requires your approval.',
      '测试连接只发送固定消息，不含日志，可能产生费用。每次云端分析都需要你授权。'],
    preview: ['Review the cloud request', '云端分析 · 脱敏预览'],
    detail: ['Review the anonymous evidence and counts below. The request body excludes raw logs, file paths, rule text and API keys. Open the full JSON to check model parameters.',
      '请核对下方的脱敏统计与匿名证据。请求正文不含日志原文、文件路径、规则原文或 API Key。切换至完整 JSON 可查看模型参数。'],
    messages: ['Messages', '消息正文'], full: ['Full JSON', '完整 JSON'],
    consent: ['I approve sending this request once. The provider may charge for it.', '我同意仅发送本次请求，并知悉服务商可能收费。'],
    send: ['Send once', '授权并发送'],
    settings: ['Loading settings…', '正在读取配置…'],
    discovering: ['Fetching model IDs…', '正在获取模型列表…'],
    testing: ['Waiting for a model reply…', '正在等待模型回复…'],
    saving: ['Saving settings…', '正在保存配置…'],
    connected: ['Connected. The model replied to the test.', '连接成功，模型已回复测试消息。'],
    invalid_endpoint: ['Use an HTTPS endpoint or a local HTTP address with a port.', '请使用 HTTPS 接口或带端口的本机 HTTP 地址。'],
    invalid_model: ['Enter a valid model ID.', '请输入有效的模型名称。'],
    invalid_key: ['Check the API key format.', '请检查 API Key 格式。'],
    key_required: ['Enter an API key for this provider.', '请输入该服务的 API Key。'],
    unauthorized: ['Access denied. Check your API key, region and model access.', '服务拒绝访问，请检查密钥、地域与模型权限。'],
    rate_limit: ['Rate limit reached. Try again later.', '已达到请求限额，请稍后重试。'],
    empty: ['No models returned. Try entering the model ID manually.', '未获取到模型，请手动输入模型名称。'],
    settings_changed: ['Settings changed elsewhere. Reopen this dialog to reload.', '配置已更新，请重新打开模型设置。'],
    save_failed: ['Could not save. Check local configuration permissions.', '无法保存，请检查本机配置目录的权限。'],
    unreachable: ['Cannot connect. Check the address and server.', '无法连接，请检查地址和模型服务。'],
    timeout: ['The model service timed out.', '模型服务响应超时。'],
    invalid_response: ['Unexpected response. Check OpenAI API compatibility.', '响应格式异常，请检查接口是否兼容 OpenAI API。'],
    error: ['Request failed. Check your settings and try again.', '请求失败，请检查配置后重试。'],
  };
  const phrase = key => (Object.hasOwn(strings, key) ? strings[key] : strings.error)[lang === 'zh' ? 1 : 0];
  const dialog = $('#settings-dialog'), provider = $('#settings-provider'), base = $('#settings-base-url');
  const key = $('#settings-api-key'), clear = $('#settings-clear-key'), region = $('#settings-region');
  const model = $('#settings-model'), list = $('#settings-list'), status = $('#settings-status');
  const preview = $('#cloud-confirm'), consent = $('#cloud-consent'), send = $('#cloud-send');
  const profiles = $('#settings-profile'), profileName = $('#settings-name'), remove = $('#settings-delete');
  let saved, selected, pending, saveTimer, cloud = false;

  function flash(text) {
    const toast = $('#settings-saved');
    toast.textContent = text;
    toast.hidden = false;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => { toast.hidden = true; }, 3000);
  }

  function options(data) {
    const labels = {local: lang === 'zh' ? '本地' : 'Local', custom: lang === 'zh' ? '自定义' : 'Custom',
      openai:'OpenAI', deepseek:'DeepSeek', qwen:'Qwen'};
    const items = (data.profiles || []).map((item, _, all) => {
      const duplicate = all.some(p => p.id !== item.id && p.name === item.name
        && p.provider === item.provider && p.model === item.model);
      const label = [item.name, labels[item.provider], item.model].filter(Boolean).join(' · ');
      return new Option(duplicate ? label + ' · ' + item.id.slice(-4) : label, item.id);
    });
    if (!data.profile_id) items.unshift(new Option(phrase('startup'), 'startup'));
    return items;
  }

  function quickSwitch(ai) {
    const menu = el('select', 'ai-profile-select');
    label(menu, phrase('quick'));
    menu.replaceChildren(...options(ai));
    if (!ai.profile_id) menu.options[0].disabled = true;
    menu.value = ai.profile_id || 'startup';
    menu.hidden = !ai.profiles?.length;
    menu.onchange = async () => {
      menu.disabled = true;
      const revision = ai.revision;
      try {
        const response = await fetch('/api/ai/activate', {
          method: 'POST', headers: {'Content-Type':'application/json'},
          body: JSON.stringify({revision, profile_id:menu.value}),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error);
        if (summary.ai?.revision === revision) applyModelSettings(result);
      } catch (error) {
        menu.value = ai.profile_id || 'startup';
        flash(phrase(error.message));
      } finally {
        menu.disabled = false;
      }
    };
    return menu;
  }

  function updateBadge(ai) {
    cloud = Boolean(ai?.cloud);
    const badge = $('.top .privacy');
    badge.classList.toggle('remote', cloud);
    badge.replaceChildren(icon(cloud ? 'globe' : 'lock'), cloud ? phrase('remote') : t('private'));
    $('#model-settings').classList.toggle('remote', cloud);
  }

  function translate() {
    $$('[data-settings]').forEach(node => { node.textContent = phrase(node.dataset.settings); });
    label($('#model-settings'), phrase('title'));
    label(list, phrase('list'));
    model.placeholder = phrase('manual');
    updateBadge({cloud});
  }

  function notice(message = '', state = '') {
    status.textContent = message;
    status.dataset.state = state;
  }

  function resetModels() {
    list.hidden = true;
    list.replaceChildren();
    notice();
  }

  function showModels(models) {
    if (!models.length) throw new Error('empty');
    list.replaceChildren(new Option(phrase('list'), ''), ...models.map(id => new Option(id, id)));
    if (!model.value) model.value = models[0];
    list.hidden = false;
    notice(lang === 'zh' ? `已获取 ${models.length} 个模型，请选择对话模型。` :
      `Found ${models.length} models. Select a chat model.`, 'ok');
  }

  function sameConnection() {
    return provider.value === selected.provider && base.value.trim().replace(/\/+$/, '') === selected.base_url;
  }

  function describeKey() {
    const stored = selected.has_key && sameConnection();
    $('#settings-remove').hidden = !stored;
    key.disabled = clear.checked;
    key.placeholder = phrase(clear.checked ? 'removed' : stored ? 'replace' :
      ['custom', 'local'].includes(provider.value) ? 'optional' : 'key');
  }

  function qwenRegion() {
    if (base.value === saved.presets.qwen) return 'cn';
    if (base.value.includes('dashscope-intl.')) return 'intl';
    if (base.value.includes('dashscope-us.')) return 'us';
    return 'workspace';
  }

  function changeEndpoint() {
    const isQwen = provider.value === 'qwen';
    if (isQwen) region.value = qwenRegion();
    base.placeholder = isQwen ? 'https://example.cn-beijing.maas.aliyuncs.com/compatible-mode/v1' : 'https://example.com/v1';
    key.value = '';
    clear.checked = false;
    describeKey();
    resetModels();
    const local = provider.value === 'local' || (provider.value === 'custom' && /^http:\/\//i.test(base.value));
    const hint = $('#settings-hint');
    hint.classList.toggle('remote', !local);
    const storage = phrase(selected.id && sameConnection() ? 'storage' : 'newConnection');
    hint.replaceChildren(icon(local ? 'lock' : 'globe'), el('span', '', storage + ' ' + phrase(local ? 'localHint' : 'cloudHint')));
  }

  function changeProvider() {
    const id = provider.value, current = id === selected.provider;
    base.value = current ? selected.base_url : saved.presets[id];
    base.readOnly = id === 'openai' || id === 'deepseek';
    model.value = current ? selected.model : '';
    $('#settings-region-field').hidden = id !== 'qwen';
    changeEndpoint();
  }

  function busy(action) {
    const disabled = Boolean(action) || !saved;
    $('#settings-fields').disabled = $('#settings-test').disabled = $('#settings-save').disabled = disabled;
    $('#settings-close').disabled = $('#settings-cancel').disabled = ['save', 'remove'].includes(action);
    dialog.setAttribute('aria-busy', String(Boolean(action)));
    if (action) notice(phrase({settings:'settings', discover:'discovering', test:'testing', save:'saving', remove:'deleting'}[action]));
  }

  async function request(action) {
    if (pending) return;
    const job = pending = new AbortController();
    busy(action);
    try {
      const payload = action === 'settings' ? {} : action === 'remove' ?
        {revision:saved.revision, profile_id:profiles.value} : {
        profile_id: profiles.value === 'startup' ? undefined : profiles.value, name:profileName.value.trim(),
        provider: provider.value, base_url: base.value.trim(), model: model.value.trim(),
        api_key: key.value.trim(), clear_key: clear.checked, revision: saved.revision,
      };
      const response = await fetch('/api/ai/' + action, {
        method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload), signal: job.signal,
      });
      const data = await response.json();
      if (job.signal.aborted) return;
      if (!response.ok) throw new Error(data.error);
      if (action === 'settings') {
        saved = data;
        if (summary.ai && summary.ai.revision !== data.revision) applyModelSettings(data);
        profiles.replaceChildren(...options(saved), new Option(phrase('addProfile'), ''));
        profiles.value = saved.profile_id || 'startup';
        changeProfile();
      } else if (action === 'discover') showModels(data.models);
      else if (action === 'test') notice(phrase('connected'), 'ok');
      else {
        key.value = '';
        dialog.close();
        applyModelSettings(data);
        flash(phrase(action === 'remove' ? 'deleted' : 'saved'));
      }
    } catch (error) {
      if (!job.signal.aborted) notice(phrase(error.message), 'error');
    } finally {
      if (pending === job) {
        pending = null;
        busy('');
      }
    }
  }

  function open() {
    if (dialog.open || preview.open) return;
    saved = null;
    key.value = base.value = model.value = '';
    clear.checked = false;
    $('#settings-remove').hidden = $('#settings-region-field').hidden = true;
    $('#settings-hint').replaceChildren();
    resetModels();
    busy('settings');
    dialog.showModal();
    request('settings');
  }

  function changeProfile() {
    selected = saved.profiles?.find(p => p.id === profiles.value)
      || (profiles.value === 'startup' ? saved : {provider:'local', base_url:saved.presets.local, model:''});
    profileName.value = selected.name || '';
    remove.hidden = !selected.id;
    provider.value = selected.provider;
    changeProvider();
  }
  profiles.onchange = changeProfile;
  remove.onclick = () => { if (selected.id && window.confirm(phrase('confirmDelete'))) request('remove'); };
  provider.onchange = changeProvider;
  region.onchange = () => {
    const suffix = region.value === 'cn' ? '' : '-' + region.value;
    base.value = region.value === 'workspace' ? '' : saved.presets.qwen.replace('dashscope.', 'dashscope' + suffix + '.');
    changeEndpoint();
    if (!base.value) base.focus();
  };
  base.oninput = changeEndpoint;
  key.oninput = resetModels;
  clear.onchange = () => { key.value = ''; describeKey(); resetModels(); };
  model.oninput = () => notice();
  list.onchange = () => {
    if (list.value) model.value = list.value;
    list.selectedIndex = 0;
    notice();
  };
  $('#model-settings').onclick = open;
  for (const action of ['discover', 'test', 'save']) $('#settings-' + action).onclick = () => request(action);
  $('#settings-close').onclick = $('#settings-cancel').onclick = () => dialog.close();
  dialog.oncancel = event => { if ($('#settings-close').disabled) event.preventDefault(); };
  dialog.onclose = () => {
    pending?.abort();
    pending = null;
    key.value = '';
  };

  function viewPayload(json) {
    $('#cloud-text').setAttribute('aria-pressed', String(!json));
    $('#cloud-json').setAttribute('aria-pressed', String(json));
    $('#cloud-messages').hidden = json;
    $('#cloud-payload').hidden = !json;
  }
  $('#cloud-text').onclick = () => viewPayload(false);
  $('#cloud-json').onclick = () => viewPayload(true);

  function authorize(data) {
    if (dialog.open || preview.open) return Promise.resolve(false);
    const destination = $('#cloud-destination'), payload = $('#cloud-payload');
    const name = [...provider.options].find(option => option.value === data.provider)?.textContent;
    destination.replaceChildren(el('b', '', name + ' · ' + data.model), el('code', '', data.endpoint));
    if (data.coverage) destination.append(Diagnosis.coverageNote(data.coverage, null, true));
    const messages = $('#cloud-messages');
    messages.replaceChildren();
    for (const message of data.body.messages) {
      messages.append(el('b', '', message.role), el('span', '', message.content));
    }
    payload.textContent = JSON.stringify(data.body, null, 2);
    viewPayload(false);
    consent.checked = false;
    send.disabled = true;
    preview.returnValue = '';
    preview.showModal();
    messages.scrollTop = payload.scrollTop = preview.scrollTop = 0;
    return new Promise(resolve => {
      preview.onclose = () => {
        const approved = preview.returnValue === 'approved' && consent.checked;
        consent.checked = false;
        messages.replaceChildren();
        payload.replaceChildren();
        destination.replaceChildren();
        resolve(approved);
      };
    });
  }

  consent.onchange = () => { send.disabled = !consent.checked; };
  send.onclick = () => { if (consent.checked) preview.close('approved'); };
  $('#cloud-close').onclick = $('#cloud-cancel').onclick = () => preview.close();
  translate();
  updateBadge(summary.ai);
  return {open, translate, updateBadge, authorize, quickSwitch};
})();
