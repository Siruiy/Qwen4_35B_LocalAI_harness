/* Local Hybrid Coding Agent 鈥?Web UI V1
 * Vanilla ES2020, no build step, no CDN. All rendering is local so the UI
 * works without internet access.
 */
(function () {
  'use strict';

  // ------------------------------------------------------------------ dom
  const $ = (sel, root) => (root || document).querySelector(sel);
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  const dom = {
    messages: $('#messages'),
    chatScroll: $('#chatScroll'),
    input: $('#input'),
    inputMeter: $('#inputMeter'),
    inputMeterText: $('#inputMeterText'),
    autoApprove: $('#autoApprove'),
    autoApproveBanner: $('#autoApproveBanner'),
    btnSend: $('#btnSend'),
    btnStop: $('#btnStop'),
    modeSelect: $('#modeSelect'),
    composerStatus: $('#composerStatus'),
    connState: $('#connState'),
    workspaceTree: $('#workspaceTree'),
    workspacePath: $('#workspacePath'),
    workspaceModal: $('#workspaceModal'),
    btnRefreshHistory: $('#btnRefreshHistory'),
    btnWorkspace: $('#btnWorkspace'),
    btnWorkspaceRefresh: $('#btnWorkspaceRefresh'),
    btnWorkspaceClose: $('#btnWorkspaceClose'),
    historyPanel: $('#historyPanel'),
    historyPanelList: $('#historyPanelList'),
    historyPanelSelectAll: $('#historyPanelSelectAll'),
    btnPanelDeleteSelected: $('#btnPanelDeleteSelected'),
    btnPanels: $('#btnPanels'),
    btnHistory: $('#btnHistory'),
    historyModal: $('#historyModal'),
    historyList: $('#historyList'),
    historyDetail: $('#historyDetail'),
    btnHistoryRefresh: $('#btnHistoryRefresh'),
    btnHistoryClose: $('#btnHistoryClose'),
    btnHistorySelectAll: $('#btnHistorySelectAll'),
    btnHistoryDeleteSelected: $('#btnHistoryDeleteSelected'),
    btnSettings: $('#btnSettings'),
    btnReset: $('#btnReset'),
    btnAbort: $('#btnAbort'),
    settingsPop: $('#settingsPop'),
    setThinking: $('#setThinking'),
    setThinkingBudget: $('#setThinkingBudget'),
    setWeb: $('#setWeb'),
    setTemperature: $('#setTemperature'),
    setEffort: $('#setEffort'),
    setShowReasoning: $('#setShowReasoning'),
    setExecutorMax: $('#setExecutorMax'),
    setHint: $('#setHint'),
    btnSaveSettings: $('#btnSaveSettings'),
    btnCloseSettings: $('#btnCloseSettings'),
    layout: $('#layout'),
    executorStatus: $('#executorStatus'),
    executorModelLabel: $('#executorModelLabel'),
    brandModelName: $('#brandModelName'),
    monTaskStatus: $('#monTaskStatus'),
    monPhase: $('#monPhase'),
    monTaskId: $('#monTaskId'),
    monTools: $('#monTools'),
    monElapsed: $('#monElapsed'),
    monSpeed: $('#monSpeed'),    monTokens: $('#monTokens'),
    monLimit: $('#monLimit'),
    monBudgetBar: $('#monBudgetBar'),
    monBudgetText: $('#monBudgetText'),
    phaseList: $('#phaseList'),
    monError: $('#monError'),
    pendingCount: $('#pendingCount'),
    pendingList: $('#pendingList'),
    modal: $('#modal'),
    modalTitle: $('#modalTitle'),
    modalPath: $('#modalPath'),
    modalNotice: $('#modalNotice'),
    editor: $('#editor'),
    btnSaveFile: $('#btnSaveFile'),
    btnCloseModal: $('#btnCloseModal'),
    toasts: $('#toasts'),
  };

  function modelName() {
    const models = (state.health && state.health.models) || [];
    const model = models.find((item) => item.role === 'executor');
    return model && (model.label || model.model) || '本地模型';
  }
  const PHASE_LABEL = {
    starting: '鍑嗗涓',
    triaging: '鍒ゆ柇鏄惁闇€瑕佽鍒',
    planning: 'Planner 姝ｅ湪瑙勫垝',
    planned: 'Planner 宸插畬鎴愯鍒',
    executing: 'Executor 姝ｅ湪鎵ц',
    tool: 'Executor 姝ｅ湪璋冪敤宸ュ叿',
    long_text: '闀挎枃鏈垎鍧楀鐞',
    waiting_approval: '绛夊緟鐢ㄦ埛瀹℃壒',
    done: '宸插畬鎴',
    failed: '澶辫触',
  };
  const PHASE_ORDER = ['executing', 'waiting_approval', 'done'];

  const DEFAULT_SETTINGS = {
    thinking: true,
    thinkingBudget: 2500,
    web: true,
    temperature: 0.2,
    effort: 'high',
    showReasoning: true,
    executorMax: 6144,
  };

  function loadSettings() {
    let saved = {};
    try {
      saved = JSON.parse(localStorage.getItem('localai.settings.v2') || '{}') || {};
    } catch (err) {
      saved = {};
    }
    return Object.assign({}, DEFAULT_SETTINGS, saved);
  }

  const state = {
    mode: 'fast',
    settings: loadSettings(),
    limits: { n_ctx: 65536, executor_n_ctx: 65536, min_output_tokens: 256 },
    live: null,
    lastMetrics: {},
    busy: false,
    task: null,
    ws: null,
    wsAttempts: 0,
    pending: new Map(),
    health: null,
    lastError: null,
    stream: null,
    thinking: null,
    toolQueue: [],
    chunk: null,
    seenUsers: new Set(),
    selectedHistory: new Set(),
    file: null,
    dirty: false,
    elapsedTimer: null,
    gotSnapshot: false,
  };

  // ------------------------------------------------------------------ utils
  function escapeHtml(text) {
    return String(text).replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[ch]));
  }

  function escapeAttr(text) {
    return escapeHtml(text).replace(/`/g, '&#96;');
  }

  function safeHref(href) {
    const value = String(href).trim();
    // ``value`` already comes from escaped text, so it is attribute-safe.
    if (/^(https?:|mailto:)/i.test(value)) return value;
    if (value.startsWith('//')) return null; // protocol-relative -> external
    if (value.startsWith('/') || value.startsWith('./') || value.startsWith('../') || value.startsWith('#')) {
      return value;
    }
    return null;
  }

  function fmtTime(ts) {
    const date = ts ? new Date(ts * 1000) : new Date();
    return date.toLocaleTimeString('zh-CN', { hour12: false });
  }

  function fmtBytes(size) {
    if (size === null || size === undefined) return '鈥';
    if (size < 1024) return size + ' B';
    if (size < 1024 * 1024) return (size / 1024).toFixed(1) + ' KB';
    return (size / 1024 / 1024).toFixed(2) + ' MB';
  }

  function fmtElapsed(seconds) {
    const total = Math.max(0, Math.floor(seconds));
    const m = Math.floor(total / 60);
    const s = total % 60;
    return m ? `${m}m ${String(s).padStart(2, '0')}s` : `${s}s`;
  }

  function fmtNum(value) {
    return Number(value || 0).toLocaleString('en-US');
  }

  function estimateTokens(text) {
    const cjk = (text.match(/[\u3000-\u9fff\uff00-\uffef]/g) || []).length;
    return Math.ceil(cjk + (text.length - cjk) / 3.5);
  }

  function updateInputMeter() {
    const text = dom.input.value;
    const estimated = estimateTokens(text);
    const context = state.limits.n_ctx || 4096;
    const ratio = estimated / context;
    dom.inputMeter.className = 'input-meter' + (ratio >= 0.9 ? ' over' : ratio >= 0.7 ? ' warn' : '');
    const hint = ratio >= 0.9
      ? ' 路 鎺ヨ繎涓婁笅鏂囦笂闄愶紝寤鸿鐢ㄣ€岄暱鏂囨湰鈥︺€嶆垨 Planner 妯″紡'
      : ratio >= 0.7 ? ' 路 鎺ヨ繎涓婇檺' : '';
    dom.inputMeterText.textContent = `${text.length} 瀛?路 绾?${fmtNum(estimated)} tokens / ${fmtNum(context)}${hint}`;
  }

  function showAutoApproveBanner(active) {
    dom.autoApproveBanner.classList.toggle('hidden', !active);
    dom.autoApprove.checked = Boolean(active);
    const label = dom.autoApprove.closest('.auto-toggle');
    if (label) label.classList.toggle('armed', Boolean(active));
  }

  function metricsFooter(metrics, wrap) {
    if (!metrics || !wrap) return;
    const parts = [];
    if (metrics.completion_tokens) parts.push(`${fmtNum(metrics.completion_tokens)} tokens`);
    if (metrics.predicted_per_second) parts.push(`${metrics.predicted_per_second} tok/s`);
    if (metrics.elapsed_ms) parts.push(fmtElapsed(metrics.elapsed_ms / 1000));
    if (metrics.max_tokens) parts.push(`涓婇檺 ${fmtNum(metrics.max_tokens)}`);
    if (metrics.prompt_tokens) parts.push(`prompt ${fmtNum(metrics.prompt_tokens)}`);
    const line = el('div', 'msg-metrics');
    line.append(el('span', '', parts.join(' 路 ')));
    if (metrics.truncated) {
      line.append(el('span', 'trunc', '鈿?杈惧埌杈撳嚭涓婇檺'));
      wrap.append(el('div', 'warn-strip',
        `杈撳嚭鍦?${fmtNum(metrics.max_tokens)} tokens 澶勮鎴柇锛屽唴瀹瑰彲鑳戒笉瀹屾暣銆傚彲鍦ㄣ€岀敓鎴愯缃€嶄腑鎻愰珮涓婇檺锛屾垨鍏抽棴妯″瀷鎬濊€冦€`));
    }
    wrap.append(line);
  }

  function toast(message, kind) {
    const node = el('div', 'toast' + (kind ? ' ' + kind : ''), message);
    dom.toasts.append(node);
    setTimeout(() => {
      node.style.opacity = '0';
      node.style.transition = 'opacity .25s';
      setTimeout(() => node.remove(), 260);
    }, 4600);
  }

  async function api(path, options) {
    const opts = Object.assign({ headers: { 'Content-Type': 'application/json' } }, options || {});
    let response;
    try {
      response = await fetch(path, opts);
    } catch (err) {
      const network = new Error('鏃犳硶杩炴帴鍚庣鏈嶅姟锛圵eb 鏈嶅姟鍙兘宸插仠姝級銆');
      network.status = 0;
      throw network;
    }
    const text = await response.text();
    let data = null;
    if (text) {
      try { data = JSON.parse(text); } catch (err) { data = null; }
    }
    if (!response.ok) {
      const message = (data && data.error && data.error.message)
        || (data && data.detail)
        || `璇锋眰澶辫触锛圚TTP ${response.status}锛`;
      const error = new Error(message);
      error.status = response.status;
      throw error;
    }
    return data;
  }

  // ------------------------------------------------------------------ markdown
  function inlineMd(text) {
    const codes = [];
    let out = escapeHtml(text);
    out = out.replace(/`([^`\n]+)`/g, (match, code) => {
      codes.push(code);
      return '\u0001' + (codes.length - 1) + '\u0001';
    });
    out = out.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
    out = out.replace(/__([^_\n]+)__/g, '<strong>$1</strong>');
    out = out.replace(/(^|[^*\w])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
    out = out.replace(/~~([^~\n]+)~~/g, '<del>$1</del>');
    out = out.replace(/\[([^\]\n]+)\]\(([^)\s]+)\)/g, (match, label, href) => {
      const safe = safeHref(href);
      return safe ? `<a href="${safe}" target="_blank" rel="noopener noreferrer">${label}</a>` : label;
    });
    out = out.replace(/\u0001(\d+)\u0001/g, (match, index) => '<code>' + codes[Number(index)] + '</code>');
    out = out.replace(/\n/g, '<br>');
    return out;
  }

  function codeBlockHtml(lang, code) {
    return '<div class="code-block"><div class="code-head"><span>' + escapeHtml(lang || 'text') +
      '</span><button class="copy" type="button" data-action="copy-code">澶嶅埗</button></div>' +
      '<pre><code>' + escapeHtml(code) + '</code></pre></div>';
  }

  function renderMarkdown(source) {
    const lines = String(source === undefined || source === null ? '' : source)
      .replace(/\r\n?/g, '\n').split('\n');
    const out = [];
    let paragraph = [];
    let index = 0;

    const flush = () => {
      if (paragraph.length) {
        out.push('<p>' + inlineMd(paragraph.join('\n')) + '</p>');
        paragraph = [];
      }
    };

    while (index < lines.length) {
      const line = lines[index];

      const fence = line.match(/^\s*```([\w+#.\-]*)\s*$/);
      if (fence) {
        flush();
        const buffer = [];
        index += 1;
        while (index < lines.length && !/^\s*```\s*$/.test(lines[index])) {
          buffer.push(lines[index]);
          index += 1;
        }
        if (index < lines.length) index += 1;
        out.push(codeBlockHtml(fence[1], buffer.join('\n')));
        continue;
      }

      if (/^\s*$/.test(line)) { flush(); index += 1; continue; }

      const heading = line.match(/^(#{1,6})\s+(.*)$/);
      if (heading) {
        flush();
        const level = Math.min(heading[1].length, 4);
        out.push(`<h${level}>${inlineMd(heading[2])}</h${level}>`);
        index += 1;
        continue;
      }

      if (/^\s*((\*|-|_)\s*){3,}$/.test(line)) { flush(); out.push('<hr>'); index += 1; continue; }

      if (/^\s*>\s?/.test(line)) {
        flush();
        const quoted = [];
        while (index < lines.length && /^\s*>\s?/.test(lines[index])) {
          quoted.push(lines[index].replace(/^\s*>\s?/, ''));
          index += 1;
        }
        out.push('<blockquote>' + quoted.map(inlineMd).join('<br>') + '</blockquote>');
        continue;
      }

      if (/^\s*[-*+]\s+/.test(line)) {
        flush();
        const items = [];
        while (index < lines.length && /^\s*[-*+]\s+/.test(lines[index])) {
          items.push(lines[index].replace(/^\s*[-*+]\s+/, ''));
          index += 1;
        }
        out.push('<ul>' + items.map((item) => '<li>' + inlineMd(item) + '</li>').join('') + '</ul>');
        continue;
      }

      if (/^\s*\d+[.)]\s+/.test(line)) {
        flush();
        const items = [];
        while (index < lines.length && /^\s*\d+[.)]\s+/.test(lines[index])) {
          items.push(lines[index].replace(/^\s*\d+[.)]\s+/, ''));
          index += 1;
        }
        out.push('<ol>' + items.map((item) => '<li>' + inlineMd(item) + '</li>').join('') + '</ol>');
        continue;
      }

      paragraph.push(line);
      index += 1;
    }
    flush();
    return out.join('\n');
  }

  // ------------------------------------------------------------------ chat
  function atBottom() {
    const scroller = dom.chatScroll;
    return scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 140;
  }

  function scrollBottom(force) {
    if (force || atBottom()) {
      dom.chatScroll.scrollTop = dom.chatScroll.scrollHeight;
    }
  }

  function messageShell(role, label) {
    const wrap = el('div', 'msg ' + role);
    const head = el('div', 'msg-head');
    head.append(el('span', 'who', label), el('span', 'when', fmtTime()));
    const bubble = el('div', 'bubble');
    wrap.append(head, bubble);
    dom.messages.append(wrap);
    scrollBottom();
    return { wrap, bubble };
  }

  function addStaticMessage(role, text, ts, quiet) {
    const labels = { user: '你', agent: `Agent · ${modelName()}`, plan: `Planner · ${modelName()} 计划`, error: '错误', system: '系统' };
    const wrap = el('div', 'msg ' + role);
    const head = el('div', 'msg-head');
    head.append(el('span', 'who', labels[role] || role), el('span', 'when', fmtTime(ts)));
    const bubble = el('div', 'bubble');
    if (role === 'user' || role === 'error' || role === 'system') {
      bubble.textContent = text;
    } else {
      bubble.innerHTML = renderMarkdown(text);
    }
    wrap.append(head, bubble);
    dom.messages.append(wrap);
    if (!quiet) scrollBottom();
    return wrap;
  }

  function renderWelcome() {
    if (dom.messages.children.length) return;
    const card = el('div', 'welcome-card');
    card.innerHTML = `<h3><span data-model-name>${modelName()}</span> 本地工作台</h3>` +
      '<p>单模型直接对话与工具调用；文件写入与 Shell 命令都需要你逐次批准。</p>' +
      '<div class="mode-cards">' +
      '<div class="mode-card"><b>对话</b><span>直接提问，模型流式回答</span></div>' +
      '<div class="mode-card"><b>工具</b><span>读写文件、搜索、联网、执行命令</span></div>' +
      '<div class="mode-card"><b>安全</b><span>写操作逐次审批，仅限 workspace</span></div>' +
      '</div>';
    dom.messages.append(card);
  }

  function thinkingRow() {
    if (state.thinking) return;
    const row = el('div', 'msg system');
    const bubble = el('div', 'bubble');
    const box = el('span', 'thinking');
    box.append(el('span', 'dot'), el('span', 'dot'), el('span', 'dot'), el('span', '', 'Agent 姝ｅ湪鎬濊€冣€'));
    bubble.append(box);
    row.append(bubble);
    dom.messages.append(row);
    state.thinking = row;
    scrollBottom();
  }

  function clearThinking() {
    if (state.thinking) {
      state.thinking.remove();
      state.thinking = null;
    }
  }

  function beginStream(kind) {
    endStream();
    clearThinking();
    const isPlan = kind === 'plan';
    const isAdvisor = kind === 'advisor';
    const label = isAdvisor ? `${modelName()} 顾问` : isPlan ? `Planner · ${modelName()} 计划` : `Agent · ${modelName()}`;
    const shell = messageShell(isAdvisor || isPlan ? 'plan' : 'agent', label);
    const stream = {
      kind,
      wrap: shell.wrap,
      bubble: shell.bubble,
      details: null,
      reasonBody: null,
      reasonMeta: null,
      reasoningText: '',
      text: '',
      pending: false,
      pendingReason: false,
    };
    shell.bubble.classList.add('streaming');
    state.stream = stream;
    return stream;
  }

  function ensureReasoningUi(stream) {
    if (stream.details || !state.settings.showReasoning) return;
    const details = el('details', 'reasoning');
    details.open = true;
    const summary = el('summary');
    summary.append(el('span', 'r-label', '鎬濊€冭繃绋'), el('span', 'r-meta', '0 瀛'));
    const body = el('div', 'r-body');
    details.append(summary, body);
    details.classList.add('streaming');
    stream.wrap.insertBefore(details, stream.bubble);
    stream.details = details;
    stream.reasonBody = body;
    stream.reasonMeta = summary.querySelector('.r-meta');
  }

  function ensureStream(kind) {
    return state.stream || beginStream(kind);
  }

  function scheduleStreamRender() {
    const stream = state.stream;
    if (!stream || stream.pending) return;
    stream.pending = true;
    requestAnimationFrame(() => {
      stream.pending = false;
      if (state.stream !== stream) return;
      stream.bubble.innerHTML = renderMarkdown(stream.text);
      scrollBottom();
    });
  }

  function streamText(text, kind) {
    const stream = ensureStream(kind || 'agent');
    clearThinking();
    stream.text += text;
    scheduleStreamRender();
  }

  function updateReasoningMeta(stream) {
    if (!stream || !stream.reasonMeta) return;
    stream.reasonMeta.textContent = `${stream.reasoningText.length} 瀛`;
  }

  function appendReasoning(text, phase) {
    if (!state.settings.showReasoning) return;
    const kind = phase === 'planner' ? 'plan' : phase === 'advisor' ? 'advisor' : 'agent';
    const stream = ensureStream(kind);
    clearThinking();
    ensureReasoningUi(stream);
    stream.reasoningText += text;
    updateReasoningMeta(stream);
    if (stream.pendingReason) return;
    stream.pendingReason = true;
    requestAnimationFrame(() => {
      stream.pendingReason = false;
      if (!stream.reasonBody) return;
      stream.reasonBody.textContent = stream.reasoningText;
      if (atBottom()) dom.chatScroll.scrollTop = dom.chatScroll.scrollHeight;
    });
  }

  function endStream(finalText, collapseReasoning) {
    const stream = state.stream;
    if (!stream) return;
    state.stream = null;
    stream.bubble.classList.remove('streaming');
    const text = typeof finalText === 'string' ? finalText : stream.text;
    if (text) {
      stream.bubble.innerHTML = renderMarkdown(text);
    } else {
      stream.bubble.remove();
    }
    if (stream.details) {
      if (!stream.reasoningText) {
        stream.details.remove();
      } else {
        stream.details.classList.remove('streaming');
        updateReasoningMeta(stream);
        if (collapseReasoning !== false) stream.details.open = false;
      }
    }
    if (!text && !stream.reasoningText) stream.wrap.remove();
    scrollBottom();
  }

  // ------------------------------------------------------------------ approvals
  function approvalTarget(approval) {
    if (approval.kind === 'write') return approval.path || '(鏈煡璺緞)';
    if (approval.kind === 'command') return approval.command || '(绌哄懡浠?';
    if (approval.kind === 'delete') return approval.path || '(鏈煡璺緞)';
    return approval.path || approval.command || approval.kind;
  }

  function actionLabel(approval) {
    if (approval.kind === 'command') return '鍛戒护鎵ц';
    if (approval.action === 'create') return '鏂板缓鏂囦欢';
    if (approval.action === 'delete') return '鍒犻櫎鏂囦欢';
    return '鏂囦欢淇敼';
  }

  function renderDiff(diff) {
    const box = el('div', 'diff');
    const lines = String(diff || '').split('\n');
    let added = 0;
    let removed = 0;
    lines.forEach((line) => {
      if (line.startsWith('+') && !line.startsWith('+++')) added += 1;
      else if (line.startsWith('-') && !line.startsWith('---')) removed += 1;
    });

    const appendRange = (from, to) => {
      for (let index = from; index < Math.min(to, lines.length); index += 1) {
        const line = lines[index];
        let cls = 'meta';
        if (line.startsWith('@@')) cls = 'hunk';
        else if (line.startsWith('+++') || line.startsWith('---')) cls = 'meta';
        else if (line.startsWith('+')) cls = 'add';
        else if (line.startsWith('-')) cls = 'del';
        const row = el('div', 'line ' + cls);
        row.append(el('span', 'ln', String(index + 1)), el('span', 'tx', line === '' ? ' ' : line));
        box.append(row);
      }
    };

    const initial = 3000;
    appendRange(0, initial);
    if (lines.length > initial) {
      const more = el('button', 'more', `鈥?杩樻湁 ${lines.length - initial} 琛岋紝鐐瑰嚮灞曞紑瀹屾暣 Diff`);
      more.type = 'button';
      more.addEventListener('click', () => {
        more.remove();
        appendRange(initial, lines.length);
      });
      box.append(more);
    }
    return { box, added, removed };
  }

  function buildApprovalCard(approval) {
    const card = el('div', 'approval');
    card.dataset.approvalId = approval.id;

    const head = el('div', 'approval-head');
    const tag = el('span', 'tag' + (approval.kind === 'command' ? ' cmd' : ''),
      approval.kind === 'command' ? 'SHELL' : 'FILE');
    head.append(tag, el('span', 'what', approvalTarget(approval)), el('span', 'state', '绛夊緟鎵瑰噯'));
    card.append(head);

    const meta = el('div', 'approval-meta');
    const addMeta = (label, value) => {
      const span = el('span');
      span.append(el('b', '', label + '锛'), document.createTextNode(value));
      meta.append(span);
    };
    addMeta('鎿嶄綔', actionLabel(approval));
    if (approval.path) addMeta('璺緞', approval.path);
    if (approval.kind === 'command') addMeta('宸ヤ綔鐩綍', approval.cwd || '鈥');
    if (approval.kind === 'write') {
      addMeta('澶у皬', `${fmtBytes(approval.size_before)} 鈫?${fmtBytes(approval.size_after)}`);
      addMeta('鍩虹嚎', approval.exists ? '淇敼宸叉湁鏂囦欢' : '鏂囦欢灏氫笉瀛樺湪');
    }
    card.append(meta);

    if (approval.purpose) {
      const purpose = el('div', 'purpose');
      purpose.textContent = 'Agent 鐨勮鏄庯細' + approval.purpose;
      card.append(purpose);
    }

    let approveBlocked = false;
    if (approval.kind === 'command') {
      const pre = el('div', 'cmd-text');
      pre.textContent = approval.command || '';
      card.append(pre);
      const warn = el('div', 'warn-strip', '璇ュ懡浠ゅ皢浠ュ綋鍓?Windows 鐢ㄦ埛鏉冮檺鎵ц锛岃鍦ㄦ壒鍑嗗墠纭鍛戒护鍐呭銆');
      card.append(warn);
    } else if (approval.kind === 'delete') {
      const warn = el('div', 'warn-strip', '鍗遍櫓锛氳鎿嶄綔浼氬垹闄ゆ枃浠讹紝涓斾笉鍙挙閿€銆');
      card.append(warn);
    } else {
      const rendered = renderDiff(approval.diff);
      if (approval.diff) {
        card.append(rendered.box);
        const summary = el('div', 'approval-meta');
        summary.append(el('span', '', `+${rendered.added} 琛?/ 鈭${rendered.removed} 琛岋紙Unified Diff锛`));
        card.append(summary);
      } else {
        card.append(el('div', 'purpose', '锛堟棤鏂囨湰宸紓锛'));
      }
      if (approval.diff_truncated) {
        approveBlocked = true;
        card.append(el('div', 'warn-strip',
          'Diff 杩囧ぇ锛屽悗绔凡鎴柇锛屾棤娉曞湪鐣岄潰瀹屾暣瀹℃牳锛涘嚭浜庡畨鍏ㄨ€冭檻宸茬姝㈡壒鍑嗐€傝璁?Agent 鎷嗗垎涓烘洿灏忕殑淇敼銆'));
      }
    }

    const actions = el('div', 'approval-actions');
    const note = el('span', 'note', '鍙湁鐐瑰嚮鈥滄壒鍑嗏€濆悗鎵嶄細鐪熸鎵ц锛涙嫆缁濅笉浼氭敼鍙樹换浣曟枃浠躲€');
    const rejectBtn = el('button', 'btn small reject', '鎷掔粷');
    const approveBtn = el('button', 'btn small approve', '鎵瑰噯');
    rejectBtn.type = 'button';
    approveBtn.type = 'button';
    rejectBtn.addEventListener('click', () => decideApproval(approval.id, false, card));
    approveBtn.addEventListener('click', () => decideApproval(approval.id, true, card));
    actions.append(note, rejectBtn, approveBtn);
    card.append(actions);

    card._approveBtn = approveBtn;
    card._rejectBtn = rejectBtn;
    if (approveBlocked) {
      approveBtn.disabled = true;
      approveBtn.title = 'Diff 杩囧ぇ鏃犳硶瀹屾暣鏄剧ず锛岀姝㈡壒鍑';
      note.textContent = 'Diff 宸茶鎴柇锛屾棤娉曞畬鏁村鏍革紝绂佹鎵瑰噯銆';
    }
    return card;
  }

  function findApprovalCard(id) {
    return dom.messages.querySelector(`.approval[data-approval-id="${id}"]`);
  }

  function addApprovalCard(approval) {
    if (findApprovalCard(approval.id)) return;
    endStream();
    clearThinking();
    dom.messages.append(buildApprovalCard(approval));
    scrollBottom();
  }

  function markApprovalDecided(id, status, label) {
    const card = findApprovalCard(id);
    state.pending.delete(id);
    renderPendingList();
    if (!card) return;
    card.classList.remove('decided-approved', 'decided-rejected');
    card.classList.add(status === 'approved' ? 'decided-approved' : 'decided-rejected');
    const stateNode = card.querySelector('.state');
    if (stateNode) {
      stateNode.textContent = (label || (status === 'approved' ? '宸叉壒鍑' : '宸叉嫆缁')) + ' 路 ' + fmtTime();
    }
    if (card._approveBtn) card._approveBtn.disabled = true;
    if (card._rejectBtn) card._rejectBtn.disabled = true;
  }

  async function decideApproval(id, approve, card) {
    if (card._approveBtn) card._approveBtn.disabled = true;
    if (card._rejectBtn) card._rejectBtn.disabled = true;
    try {
      await api(`/api/approvals/${encodeURIComponent(id)}/${approve ? 'approve' : 'reject'}`, { method: 'POST' });
      markApprovalDecided(id, approve ? 'approved' : 'rejected');
      toast(approve ? '宸叉壒鍑嗚鎿嶄綔' : '宸叉嫆缁濊鎿嶄綔', approve ? 'ok' : undefined);
    } catch (err) {
      toast(err.message, 'error');
      if (err.status === 404 || err.status === 409) {
        // The server is authoritative: re-read the real status instead of
        // guessing, so the card never shows "rejected" for a write that ran.
        try {
          const data = await api('/api/approvals');
          const found = (data.recent || []).find((item) => item.id === id);
          if (found) markApprovalDecided(id, found.status);
        } catch (refreshError) {
          /* keep the card as-is; the next snapshot reconciles it */
        }
      } else if (card._approveBtn) {
        card._approveBtn.disabled = false;
        card._rejectBtn.disabled = false;
      }
    }
  }

  function renderPendingList() {
    dom.pendingCount.textContent = String(state.pending.size);
    dom.btnAbort.classList.toggle('hidden', state.pending.size === 0);
    dom.pendingList.innerHTML = '';
    if (!state.pending.size) {
      dom.pendingList.append(el('span', 'muted', '鏃'));
      return;
    }
    for (const approval of state.pending.values()) {
      const button = el('button', 'pending-item');
      button.type = 'button';
      button.append(
        el('span', 'k', approval.kind === 'command' ? 'CMD' : 'FILE'),
        el('span', 'p', approvalTarget(approval)),
      );
      button.title = '婊氬姩鍒板鎵瑰崱鐗';
      button.addEventListener('click', () => {
        const card = findApprovalCard(approval.id);
        if (card) {
          card.scrollIntoView({ behavior: 'smooth', block: 'center' });
          card.style.outline = '2px solid rgba(232,176,75,.65)';
          setTimeout(() => { card.style.outline = ''; }, 1200);
        }
      });
      dom.pendingList.append(button);
    }
  }

  // ------------------------------------------------------------------ tool / command rows
  function addToolRow(name, args) {
    endStream();
    clearThinking();
    const row = el('div', 'tool-row');
    row.append(
      el('span', 'tool-name', name || 'tool'),
      el('span', 'tool-args', args || ''),
      el('span', 'tool-state', '鎵ц涓€'),
    );
    dom.messages.append(row);
    state.toolQueue.push(row);
    scrollBottom();
  }

  function finishToolRow(event) {
    const row = state.toolQueue.shift();
    if (!row) return;
    const result = String(event.result || '');
    const denied = /^(User denied|Write denied|Write aborted|Command denied)/.test(result);
    row.classList.add(event.ok ? 'done' : denied ? 'denied' : 'failed');
    const stateNode = row.querySelector('.tool-state');
    if (stateNode) stateNode.textContent = event.ok ? '瀹屾垚' : denied ? '琚嫆缁' : '澶辫触';
    row.title = result.slice(0, 1200);
  }

  function addCommandOutput(event) {
    const card = el('div', 'cmd-card');
    const head = el('div', 'cmd-head');
    head.append(el('span', '', '鍛戒护杈撳嚭'), el('span', 'code', event.command || ''));
    const exit = el('span', 'exit' + (event.timed_out ? ' bad' : event.exit_code === 0 ? ' ok' : ' bad'),
      event.timed_out ? '瓒呮椂' : `exit ${event.exit_code}`);
    head.append(exit);
    card.append(head);
    const stdout = String(event.stdout || '');
    const stderr = String(event.stderr || '');
    const out = el('pre');
    out.textContent = stdout || '(鏃犳爣鍑嗚緭鍑?';
    card.append(out);
    if (stderr) {
      const err = el('pre', 'err');
      err.textContent = stderr;
      card.append(err);
    }
    dom.messages.append(card);
    scrollBottom();
  }

  // ------------------------------------------------------------------ monitor
  function isRoleBusy(role) {
    const task = state.task;
    if (!task || task.status !== 'running') return false;
    if (role === 'planner') {
      return task.phase === 'planning' || task.phase === 'planned';
    }
    return ['executing', 'tool', 'waiting_approval', 'starting'].indexOf(task.phase) !== -1;
  }

  function renderModelPills() {
    const models = (state.health && state.health.models) || [];
    models.forEach((model) => {
      const role = model.role;
      const pill = document.querySelector(`.pill[data-role="${role}"]`);
      const statusNode = dom.executorStatus;
      const busy = isRoleBusy(role);
      const cls = model.online ? (busy ? 'busy' : 'online') : 'offline';
      if (pill) {
        const operation = state.modelOperations && state.modelOperations[model.name];
        const working = operation && operation.state === 'running';
        pill.className = 'pill ' + (working ? 'busy' : cls);
        const badge = pill.querySelector('b');
        const nameNode = pill.querySelector('.pill-text');
        if (nameNode) nameNode.textContent = model.label || model.model || '本地模型';
        if (badge) badge.textContent = working ? (operation.action === 'start' ? '鍚姩涓€' : '鍋滄涓€') : model.online ? (busy ? '蹇欑' : '鍦ㄧ嚎') : '绂荤嚎';
        pill.title = working ? operation.message : `${model.label || model.model} 路 鐐瑰嚮${model.online ? '鍋滄' : '鍚姩'}`;
      }
      if (role === 'executor') {
        const welcomeName = document.querySelector('[data-model-name]');
        if (welcomeName) welcomeName.textContent = model.label || model.model || '本地模型';
      }
      if (role === 'executor' && dom.executorModelLabel) {
        dom.executorModelLabel.textContent = model.label || model.model || '本地模型';
      }
      if (role === 'executor' && dom.brandModelName) {
        dom.brandModelName.textContent = model.label || model.model || '本地模型';
      }
      if (statusNode) {
        statusNode.className = 'status ' + cls;
        statusNode.textContent = model.online ? (busy ? '蹇欑' : '鍦ㄧ嚎') : '绂荤嚎';
      }
    });
  }

  function updatePhases() {
    const task = state.task;
    const mode = task ? task.mode : state.mode;
    const skippedPlanning = Boolean(task && task.mode === 'deep' && task.needs_planning === false);
    const phases = Array.from(dom.phaseList.querySelectorAll('li'));
    phases.forEach((item) => {
      const phase = item.dataset.phase;
      item.classList.remove('active', 'done', 'failed', 'skipped');
      const applicable = !(mode === 'fast' && (phase === 'planning' || phase === 'planned'))
        && !(mode === 'planner' && (phase === 'executing' || phase === 'waiting_approval'));
      item.classList.toggle('hidden', !applicable);
      if (skippedPlanning && (phase === 'planning' || phase === 'planned')) item.classList.add('skipped');
    });
    if (!task) return;
    let current = task.phase === 'tool' ? 'executing' : task.phase;
    if (task.phase === 'triaging') {
      current = task.needs_planning === false ? 'executing' : 'planning';
    }
    if (task.phase === 'failed') current = 'done';
    if (task.phase === 'starting') current = mode === 'fast' ? 'executing' : 'planning';
    const currentIndex = PHASE_ORDER.indexOf(current);
    phases.forEach((item) => {
      if (item.classList.contains('hidden')) return;
      const index = PHASE_ORDER.indexOf(item.dataset.phase);
      if (index < 0) return;
      if (index < currentIndex) item.classList.add('done');
      else if (index === currentIndex) {
        if (task.phase === 'failed') item.classList.add('failed');
        else if (task.status === 'completed') item.classList.add('done');
        else item.classList.add('active');
      }
    });
  }

  function updateMonitor() {
    const task = state.task;
    const statusText = !task ? '绌洪棽'
      : task.status === 'running' ? '杩愯涓'
        : task.status === 'completed' ? '宸插畬鎴' : '澶辫触';
    dom.monTaskStatus.textContent = statusText;
    dom.monTaskStatus.style.color = !task ? '' : task.status === 'error' ? 'var(--red)' : task.status === 'completed' ? 'var(--green)' : 'var(--amber)';
    dom.monPhase.textContent = task ? (PHASE_LABEL[task.phase] || task.phase) : '鈥';
    dom.monTaskId.textContent = task ? task.id : '鈥';
    dom.monTools.textContent = String(task ? task.tool_calls || 0 : 0);

    const lastError = (task && task.error) || (state.lastError && state.lastError.message) || null;
    dom.monError.textContent = lastError || '鏃';
    dom.monError.classList.toggle('has', Boolean(lastError));

    updatePhases();
    renderModelPills();
    updateMetricsMonitor();
    updateComposer();
    updateElapsed();
  }

  function updateMetricsMonitor() {
    const live = state.live;
    if (live) {
      dom.monSpeed.textContent = `${fmtNum(live.tokens)} tok 路 ${live.tokens_per_second} tok/s`;
      dom.monTokens.textContent = `鈮${fmtNum(live.prompt_tokens_estimated)} / ${fmtNum(live.tokens)}锛堜及绠?Prompt / 宸茬敓鎴愶級`;
      dom.monLimit.textContent = fmtNum(live.max_tokens);
      const ctx = live.n_ctx || state.limits.executor_n_ctx || state.limits.n_ctx || 65536;
      const used = (live.prompt_tokens_estimated || 0) + (live.tokens || 0);
      const pct = ctx ? Math.min(100, (used / ctx) * 100) : 0;
      dom.monBudgetBar.style.width = pct + '%';
      dom.monBudgetText.textContent = `涓婁笅鏂囦及绠?${fmtNum(used)} / ${fmtNum(ctx)} tokens锛${pct.toFixed(1)}%锛`;
      return;
    }
    const metrics = state.lastMetrics.executor || state.lastMetrics.planner;
    if (!metrics) {
      dom.monSpeed.textContent = '鈥';
      dom.monTokens.textContent = '鈥';
      dom.monLimit.textContent = '鈥';
      dom.monBudgetBar.style.width = '0%';
      dom.monBudgetText.textContent = '鈥';
      return;
    }
    dom.monSpeed.textContent = metrics.predicted_per_second ? `${metrics.predicted_per_second} tok/s` : '鈥';
    dom.monTokens.textContent = `${fmtNum(metrics.prompt_tokens)} / ${fmtNum(metrics.completion_tokens)}`;
    dom.monLimit.textContent = fmtNum(metrics.max_tokens);
    const ctx = state.limits.executor_n_ctx || state.limits.n_ctx || 65536;
    const used = (metrics.prompt_tokens || 0) + (metrics.completion_tokens || 0);
    const pct = ctx ? Math.min(100, (used / ctx) * 100) : 0;
    dom.monBudgetBar.style.width = pct + '%';
    dom.monBudgetText.textContent = `涓婁笅鏂?${fmtNum(used)} / ${fmtNum(ctx)} tokens锛${pct.toFixed(1)}%锛`;
  }

  function updateElapsed() {
    const task = state.task;
    if (!task) { dom.monElapsed.textContent = '鈥'; return; }
    const end = task.ended_at || (task.status === 'running' ? Date.now() / 1000 : task.started_at);
    dom.monElapsed.textContent = fmtElapsed(end - task.started_at);
  }

  function updateComposer() {
    const task = state.task;
    const waiting = state.pending.size > 0;
    const running = state.busy || (task && task.status === 'running');
    dom.btnSend.disabled = Boolean(running);
    dom.btnStop.classList.toggle('hidden', !running);
    dom.autoApprove.disabled = Boolean(running);
    dom.input.disabled = false;
    if (dom.modeSelect) {
      Array.from(dom.modeSelect.querySelectorAll('.mode')).forEach((button) => {
        button.disabled = Boolean(running);
      });
    }
    dom.composerStatus.classList.toggle('busy', Boolean(running));
    dom.composerStatus.classList.toggle('error', Boolean(task && task.status === 'error'));
    if (waiting) {
      dom.composerStatus.textContent = '鈿?鏈夋搷浣滅瓑寰呬綘鎵瑰噯锛氳鍦ㄤ笂鏂瑰鎵瑰崱鐗囦腑閫夋嫨鈥滄壒鍑嗏€濇垨鈥滄嫆缁濃€濄€';
    } else if (running) {
      const live = state.live;
      if (state.chunk && state.chunk.total) {
        dom.composerStatus.textContent =
          `鈻?闀挎枃鏈細绗?${state.chunk.index + 1}/${state.chunk.total} 娈靛鐞嗕腑鈥`;
      } else if (live && live.tokens) {
        dom.composerStatus.textContent = `鈻?${PHASE_LABEL[task.phase] || '姝ｅ湪鎵ц'} 路 ${fmtNum(live.tokens)} tokens 路 ${live.tokens_per_second} tok/s`;
      } else {
        dom.composerStatus.textContent = `鈻?${PHASE_LABEL[task.phase] || '姝ｅ湪鎵ц'}鈥`;
      }
    } else if (task && task.status === 'error') {
      dom.composerStatus.textContent = '鉁?涓婁竴涓换鍔″け璐ワ細' + (task.error || '鏈煡閿欒');
    } else {
      dom.composerStatus.textContent = '灏辩华 路 Enter 鍙戦€侊紝Shift+Enter 鎹㈣';
    }
  }

  // ------------------------------------------------------------------ events
  function setTaskPhase(phase) {
    if (!state.task) return;
    state.task.phase = phase;
    updateMonitor();
  }

  function startTaskFromEvent(event) {
    state.busy = true;
    state.task = {
      id: event.task_id,
      mode: event.mode,
      text: event.text,
      status: 'running',
      phase: 'starting',
      started_at: event.ts || Date.now() / 1000,
      ended_at: null,
      error: null,
      tool_calls: 0,
      approvals: 0,
      thinking: event.thinking !== false,
      planner_max_tokens: event.planner_max_tokens || 0,
      executor_max_tokens: event.executor_max_tokens || 0,
      auto_triage: event.auto_triage !== false,
      needs_planning: null,
      auto_approve: Boolean(event.auto_approve),
      long_text: Boolean(event.long_text),
      long_text_chars: event.long_text_chars || 0,
    };
    if (event.auto_approve) showAutoApproveBanner(true);
    state.chunk = null;
    if (!state.seenUsers.has(event.task_id)) {
      state.seenUsers.add(event.task_id);
      addStaticMessage('user', event.text, event.ts);
    }
    endStream('', true);
    clearThinking();
    updateMonitor();
  }

  function applySnapshot(snapshot) {
    if (!snapshot) return;
    state.gotSnapshot = true;
    state.busy = Boolean(snapshot.busy);
    state.task = snapshot.task || null;
    state.lastError = snapshot.last_error || null;
    state.chunk = null;
    showAutoApproveBanner(Boolean(snapshot.busy && snapshot.task && snapshot.task.auto_approve));
    if (snapshot.limits) {
      state.limits = snapshot.limits;
      refreshLimitHint();
    }
    state.live = null;
    state.lastMetrics = {};
    state.pending = new Map();
    (snapshot.pending_approvals || []).forEach((approval) => state.pending.set(approval.id, approval));
    state.seenUsers = new Set();

    dom.messages.innerHTML = '';
    state.stream = null;
    state.thinking = null;
    state.toolQueue = [];

    const transcript = snapshot.transcript || [];
    transcript.forEach((entry) => {
      if (entry.role === 'user' && entry.task_id) state.seenUsers.add(entry.task_id);
      const role = ['user', 'agent', 'plan', 'error', 'system'].indexOf(entry.role) !== -1 ? entry.role : 'system';
      addStaticMessage(role, entry.text, entry.ts, true);
    });
    (snapshot.pending_approvals || []).forEach((approval) => addApprovalCard(approval));
    if (!dom.messages.children.length) renderWelcome();

    const workspace = snapshot.workspace;
    if (workspace) dom.workspacePath.textContent = workspace;
    dom.workspacePath.title = workspace || 'workspace';

    renderPendingList();
    updateMonitor();
    if (snapshot.busy) {
      toast('妫€娴嬪埌姝ｅ湪杩愯鐨勪换鍔★紝宸叉仮澶嶄换鍔＄姸鎬侊紙鏈樉绀虹殑鍘嗗彶宸ュ叿浜嬩欢鍙兘闇€瑕侀噸鏂版墽琛岋級銆', undefined);
    }
  }

  function handleEvent(event) {
    switch (event.type) {
      case 'snapshot':
        applySnapshot(event.data);
        break;

      case 'task_started':
        state.live = null;
        state.lastMetrics = {};
        startTaskFromEvent(event);
        toast('浠诲姟宸插紑濮嬶紙' + (modelName()) + '锛');
        break;

      case 'planner_started':
        clearThinking();
        beginStream('plan');
        state.live = { phase: 'planner', tokens: 0, tokens_per_second: 0, max_tokens: event.max_tokens || 0 };
        thinkingRow();
        setTaskPhase('planning');
        break;

      case 'triage_decided':
        if (state.task) {
          state.task.needs_planning = Boolean(event.needs_planning);
          state.task.phase = 'triaging';
        }
        updateMonitor();
        break;

      case 'planner_skipped':
        addStaticMessage('system',
          `宸茶烦杩囪鍒掞紙${event.reason || '绠€鍗曚换鍔'}锛夛紝鐢?Qwen4 35B 鐩存帴鎵ц銆`, event.ts);
        break;

      case 'long_text_planned':
        state.chunk = { index: 0, total: event.chunks || 0 };
        addStaticMessage('system',
          `闀挎枃鏈細鍏?${event.chunks} 娈碉紙${
            { planner: '35B 鍒囧垎', fallback: '鑷姩鍒嗘', single: '鍗曟' }[event.method] || event.method
          }锛夛紝${fmtNum(event.total_chars)} 瀛楃銆`, event.ts);
        updateComposer();
        break;

      case 'chunk_started':
        state.chunk = { index: event.index || 0, total: event.total || 0 };
        updateComposer();
        break;

      case 'chunk_completed':
        updateComposer();
        break;

      case 'chunk_merge_started':
        state.chunk = null;
        updateComposer();
        break;

      case 'planner_delta':
        if (!state.stream || state.stream.kind !== 'plan') beginStream('plan');
        streamText(event.text || '');
        break;

      case 'reasoning_delta':
        appendReasoning(event.text || '', event.phase || 'executor');
        break;

      case 'model_progress':
        state.live = {
          phase: event.phase || 'executor',
          tokens: event.tokens || 0,
          prompt_tokens_estimated: event.prompt_tokens_estimated || 0,
          n_ctx: event.n_ctx || state.limits.executor_n_ctx || state.limits.n_ctx,
          tokens_per_second: event.tokens_per_second || 0,
          max_tokens: event.max_tokens || 0,
        };
        updateMetricsMonitor();
        updateComposer();
        break;

      case 'model_metrics':
        state.live = null;
        state.lastMetrics[event.phase || 'executor'] = event;
        updateMetricsMonitor();
        break;

      case 'budget_clamped':
        addStaticMessage('system',
          `涓婁笅鏂囬绠椾笉瓒筹細杈撳嚭涓婇檺浠?${fmtNum(event.requested)} 鑷姩涓嬭皟鍒?${fmtNum(event.effective)} tokens`
          + `锛坧rompt 绾?${fmtNum(event.prompt_tokens_estimated)} tokens锛屼笂涓嬫枃 ${fmtNum(event.n_ctx)}锛夈€`,
          event.ts);
        break;

      case 'thinking_retry':
        addStaticMessage('system',
          event.phase === 'planner'
            ? '鎬濊€冭€楀敖浜嗚緭鍑洪绠楋紝宸插叧闂€濊€冮噸璇曡鍒掋€'
            : '鎬濊€冭€楀敖浜嗚緭鍑洪绠楋紝宸插叧闂€濊€冮噸璇曞洖绛斻€',
          event.ts);
        break;

      case 'context_compaction_started':
        addStaticMessage('system', '涓婁笅鏂囪秴闄愶紝姝ｅ湪璇?35B 鍘嬬缉鍘嗗彶骞跺噯澶囨柊浼氳瘽鈥', event.ts);
        break;

      case 'context_compacted':
        addStaticMessage('system',
          `宸插帇缂?${event.summarized || 0} 鏉℃棫娑堟伅涓?${fmtNum(event.summary_chars || 0)} 瀛楁憳瑕侊紝杩涘叆鏂颁細璇濄€`,
          event.ts);
        break;

      case 'context_compaction_failed':
        addStaticMessage('system', '鍘嗗彶鍘嬬缉澶辫触锛屾敼鐢ㄤ涪寮冩棫娑堟伅锛' + (event.error || ''), event.ts);
        break;

      case 'tool_json_retry':
        addStaticMessage('system', '宸ュ叿璋冪敤鍙傛暟涓嶆槸鍚堟硶 JSON锛屽凡瑕佹眰妯″瀷鎷嗗垎鍐呭鍚庨噸璇曘€', event.ts);
        break;

      case 'thinking_escalated':
        addStaticMessage('system', '鎬濊€冭秴闄愶紝姝ｅ湪璇?35B 椤鹃棶鍗忓姪鈥', event.ts);
        break;

      case 'advisor_started':
        beginStream('advisor');
        break;

      case 'advisor_context':
        addStaticMessage('system',
          `宸叉妸 Qwen4 35B 鐨?${fmtNum(event.chars || 0)} 瀛楁€濊€冨唴瀹逛氦缁?35B 椤鹃棶澶勭悊銆`, event.ts);
        break;

      case 'advisor_delta':
        streamText(event.text || '', 'advisor');
        break;

      case 'advisor_retry':
        addStaticMessage('system', '椤鹃棶鎬濊€冭揪鍒伴绠楋紝宸插叧闂€濊€冮噸璇曘€', event.ts);
        break;

      case 'advisor_ready': {
        const wrap = state.stream ? state.stream.wrap : null;
        endStream(event.text || '', true);
        if (wrap) metricsFooter(event.metrics, wrap);
        break;
      }

      case 'advisor_failed':
        addStaticMessage('system', '35B 椤鹃棶璋冪敤澶辫触锛' + (event.error || '鏈煡閿欒'), event.ts);
        break;

      case 'planner_completed': {
        const wrap = state.stream ? state.stream.wrap : null;
        endStream(event.plan || undefined, true);
        clearThinking();
        if (wrap) metricsFooter(event.metrics, wrap);
        state.live = null;
        setTaskPhase('planned');
        updateMonitor();
        break;
      }

      case 'executor_started':
        clearThinking();
        thinkingRow();
        state.live = { phase: 'executor', tokens: 0, tokens_per_second: 0, max_tokens: event.max_tokens || 0 };
        setTaskPhase('executing');
        break;

      case 'agent_delta':
        streamText(event.text || '');
        break;

      case 'agent_message': {
        clearThinking();
        const text = event.text || '';
        const wrap = state.stream ? state.stream.wrap : null;
        endStream(text, true);
        if (wrap) metricsFooter(event.metrics, wrap);
        if (!text) {
          if (event.truncated) {
            addStaticMessage('system',
              `妯″瀷鍦?${fmtNum(event.max_tokens)} tokens 鍐呭彧杈撳嚭浜嗘€濊€冨唴瀹癸紝娌℃湁缁欏嚭绛斿`
              + `锛堟€濊€冪害 ${fmtNum(event.reasoning_chars)} 瀛楋級銆傝鍦ㄣ€岀敓鎴愯缃€嶄腑鎻愰珮 Executor 杈撳嚭涓婇檺锛屾垨鍏抽棴妯″瀷鎬濊€冦€`,
              event.ts);
          } else if (event.warning) {
            addStaticMessage('system', event.warning, event.ts);
          } else {
            addStaticMessage('system', '妯″瀷杩斿洖浜嗙┖鍝嶅簲銆傝繖閫氬父鎰忓懗鐫€宸ュ叿璋冪敤鎴栬亰澶╂ā鏉夸笉鍏煎銆', event.ts);
          }
        }
        state.live = null;
        updateMonitor();
        break;
      }

      case 'tool_call':
        if (state.task) state.task.tool_calls = (state.task.tool_calls || 0) + 1;
        addToolRow(event.name, event.arguments);
        setTaskPhase('tool');
        break;

      case 'tool_result':
        finishToolRow(event);
        break;

      case 'command_output':
        addCommandOutput(event);
        break;

      case 'approval_required':
        state.pending.set(event.id, event);
        if (state.task) state.task.approvals = (state.task.approvals || 0) + 1;
        addApprovalCard(event);
        renderPendingList();
        setTaskPhase('waiting_approval');
        break;

      case 'approval_completed':
        markApprovalDecided(event.id, event.status, event.auto ? '鑷姩鎵瑰噯' : undefined);
        if (state.task && state.task.status === 'running') state.task.phase = 'executing';
        updateMonitor();
        break;

      case 'task_completed':
        if (state.task && event.task_id && state.task.id !== event.task_id) break;
        state.busy = false;
        if (state.task) {
          state.task.status = 'completed';
          state.task.phase = 'done';
          state.task.ended_at = event.ts || Date.now() / 1000;
        }
        clearThinking();
        endStream();
        updateMonitor();
        toast('浠诲姟瀹屾垚 路 ' + Math.round((event.elapsed_ms || 0) / 100) / 10 + 's', 'ok');
        break;

      case 'task_error':
        if (state.task && event.task_id && state.task.id !== event.task_id) break;
        state.busy = false;
        if (state.task) {
          state.task.status = 'error';
          state.task.phase = 'failed';
          state.task.error = event.message;
          state.task.ended_at = event.ts || Date.now() / 1000;
        }
        clearThinking();
        endStream();
        addStaticMessage('error', `${event.error_type || 'Error'}: ${event.message || '鏈煡閿欒'}`, event.ts);
        updateMonitor();
        toast('浠诲姟澶辫触锛' + (event.message || '鏈煡閿欒'), 'error');
        break;

      case 'task_cancelled':
        if (state.task) state.task.status = 'cancelled';
        toast('浠诲姟宸插仠姝');
        break;

      case 'task_finished':
        if (state.task && event.task_id && state.task.id !== event.task_id) break;
        state.busy = false;
        state.chunk = null;
        showAutoApproveBanner(false);
        if (state.task) {
          if (event.status === 'completed' && state.task.status === 'running') {
            state.task.status = 'completed';
            state.task.phase = 'done';
          }
        }
        updateMonitor();
        renderHistoryPanel();
        break;

      case 'session_reset':
        state.task = null;
        state.busy = false;
        state.pending = new Map();
        dom.messages.innerHTML = '';
        state.stream = null;
        state.thinking = null;
        state.seenUsers = new Set();
        renderWelcome();
        renderPendingList();
        updateMonitor();
        toast('浼氳瘽宸查噸缃');
        renderHistoryPanel();
        break;

      case 'session_restored':
        api('/api/session').then(applySnapshot).catch(() => {});
        renderHistoryPanel();
        toast('浼氳瘽宸蹭粠鍘嗗彶鎭㈠');
        break;

      case 'model_status':
        break;

      default:
        break;
    }
  }

  function onEventWrapped(event) {
    try {
      handleEvent(event);
    } catch (err) {
      console.error('event handling failed', err, event);
    }
  }

  // ------------------------------------------------------------------ websocket
  function setConn(kind, text) {
    dom.connState.className = 'conn ' + kind;
    dom.connState.textContent = text;
  }

  function connectWS() {
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    let socket;
    try {
      socket = new WebSocket(`${protocol}//${location.host}/ws`);
    } catch (err) {
      setConn('offline', '鏃犳硶杩炴帴');
      scheduleReconnect();
      return;
    }
    state.ws = socket;
    setConn('retry', '杩炴帴涓');

    socket.addEventListener('open', () => {
      state.wsAttempts = 0;
      setConn('online', '宸茶繛鎺');
      try { socket.send(JSON.stringify({ type: 'hello' })); } catch (err) { /* ignore */ }
      refreshHealth();
    });
    socket.addEventListener('message', (message) => {
      let parsed;
      try { parsed = JSON.parse(message.data); } catch (err) { return; }
      onEventWrapped(parsed);
    });
    socket.addEventListener('close', () => {
      if (state.ws === socket) state.ws = null;
      setConn('offline', '宸叉柇寮€');
      scheduleReconnect();
    });
    socket.addEventListener('error', () => {
      try { socket.close(); } catch (err) { /* ignore */ }
    });
  }

  function scheduleReconnect() {
    const attempt = state.wsAttempts += 1;
    const delay = Math.min(15000, 700 * Math.pow(1.7, Math.min(attempt, 6)));
    setConn('retry', '閲嶈繛涓');
    setTimeout(() => {
      if (!state.ws) connectWS();
    }, delay);
  }

  // ------------------------------------------------------------------ health
  async function refreshHealth() {
    let modelStatus = null;
    try {
      modelStatus = await api('/api/models/status');
      state.modelOperations = modelStatus.operations || {};
      if (state.modelOperations.executor && ['completed', 'error'].includes(state.modelOperations.executor.state)
          && state.modelOperations.executor.state !== state.lastModelOperationState) {
        const operation = state.modelOperations.executor;
        toast(operation.message, operation.state === 'error' ? 'error' : 'success');
        state.lastModelOperationState = operation.state;
      }
      const previous = new Map(((state.health && state.health.models) || []).map((model) => [model.role, model]));
      const authoritative = (modelStatus.models || []).map((model) => Object.assign({}, previous.get(model.name) || {}, model, { role: model.name }));
      state.health = Object.assign({}, state.health || {}, { models: authoritative });
      renderModelPills();
    } catch (modelError) {
      // Retain the last known model state; a transient status request failure
      // must not turn a still-serving model into an offline indicator.
      if (state.health && state.health.models) {
        state.health.models.forEach((model) => { model.detail = modelError.message; });
      }
    }
    try {
      const health = await api('/api/health');
      const modelStates = state.health && state.health.models;
      state.health = Object.assign({}, health, { models: modelStates || health.models || [] });
      if (health.limits) {
        state.limits = health.limits;
        refreshLimitHint();
      }
      renderModelPills();
      if (Object.values(state.modelOperations || {}).some((operation) => operation.state === 'running')) {
        setTimeout(refreshHealth, 1500);
      }
      if (typeof health.busy === 'boolean' && health.busy !== state.busy) {
        state.busy = health.busy;
        if (!health.busy && state.task && state.task.status === 'running') {
          state.task.status = 'completed';
          state.task.phase = 'done';
        }
        updateMonitor();
      }
    } catch (err) {
      state.lastHealthError = err.message;
      // /api/health also reports task/session state. Its failure is not proof
      // that the model itself is offline; /api/models/status owns that signal.
      if (!modelStatus && !(state.health && state.health.models)) {
        state.health = { models: [{ role: 'executor', name: 'executor', label: 'Qwen4 35B', online: false, url: 'http://127.0.0.1:8080', model: 'qwen4-35b', detail: err.message }] };
      }
      renderModelPills();
    }
  }

  async function toggleExecutorModel() {
    const models = (state.health && state.health.models) || [];
    const online = models.some((model) => model.role === 'executor' && model.online);
    const pill = document.querySelector('.pill[data-role="executor"]');
    if (pill) pill.classList.add('busy');
    try {
      await api(`/api/models/executor/${online ? 'stop' : 'start'}`, {
        method: 'POST', body: online ? '{}' : JSON.stringify({}),
      });
      toast(online ? '宸叉彁浜ゅ仠姝㈣姹傘€' : '宸叉彁浜ゅ惎鍔ㄨ姹傦紱妯″瀷鍔犺浇鍙兘闇€瑕佷竴娈垫椂闂淬€');
      refreshHealth();
    } catch (err) {
      toast(err.message, 'error');
      refreshHealth();
    }
  }

  // ------------------------------------------------------------------ file tree
  async function loadRootTree() {
    dom.workspaceTree.innerHTML = '';
    dom.workspaceTree.append(el('div', 'muted pad', '鍔犺浇涓€'));
    try {
      const data = await api('/api/workspace/tree?path=.');
      dom.workspaceTree.innerHTML = '';
      if (!data.entries.length) {
        dom.workspaceTree.append(el('div', 'muted pad', 'Workspace 涓虹┖'));
        return;
      }
      dom.workspaceTree.append(buildTreeLevel(data.entries));
    } catch (err) {
      dom.workspaceTree.innerHTML = '';
      dom.workspaceTree.append(el('div', 'muted pad', '鍔犺浇澶辫触锛' + err.message));
    }
  }

  function buildTreeLevel(entries) {
    const container = el('div', 'tree-level');
    entries.forEach((entry) => {
      const node = el('div', 'tree-node');
      const row = el('button', 'tree-row ' + (entry.type === 'dir' ? 'dir' : 'file'));
      row.type = 'button';
      const caret = el('span', 'caret', entry.type === 'dir' ? '鈻' : '');
      const icon = el('span', 'ico', entry.type === 'dir' ? '鈻' : '鈼');
      const name = el('span', 'name', entry.name);
      row.append(caret, icon, name);
      row.title = entry.path + (entry.type === 'file' ? ` 路 ${fmtBytes(entry.size)}` : '');
      node.append(row);

      if (entry.type === 'dir') {
        const children = el('div', 'tree-children hidden');
        node.append(children);
        row.addEventListener('click', async () => {
          const open = !children.classList.contains('hidden');
          if (open) {
            children.classList.add('hidden');
            row.classList.remove('open');
            return;
          }
          if (!children.dataset.loaded) {
            children.dataset.loaded = '1';
            children.append(el('div', 'muted pad', '鍔犺浇涓€'));
            try {
              const data = await api('/api/workspace/tree?path=' + encodeURIComponent(entry.path));
              children.innerHTML = '';
              if (!data.entries.length) children.append(el('div', 'muted pad', '锛堢┖鐩綍锛'));
              else children.append(buildTreeLevel(data.entries));
            } catch (err) {
              children.innerHTML = '';
              children.append(el('div', 'muted pad', '鍔犺浇澶辫触锛' + err.message));
              children.dataset.loaded = '';
            }
          }
          children.classList.remove('hidden');
          row.classList.add('open');
        });
      } else {
        row.addEventListener('click', () => openFile(entry.path, row));
      }
      container.append(node);
    });
    return container;
  }

  // ------------------------------------------------------------------ file modal
  function showNotice(text, kind, action) {
    dom.modalNotice.className = 'notice' + (kind === 'error' ? ' error' : '');
    dom.modalNotice.innerHTML = '';
    if (!text) {
      dom.modalNotice.classList.add('hidden');
      return;
    }
    dom.modalNotice.append(el('span', '', text));
    if (action && action.label) {
      const button = el('button', 'btn small', action.label);
      button.type = 'button';
      button.addEventListener('click', action.onClick);
      dom.modalNotice.append(button);
    }
    dom.modalNotice.classList.remove('hidden');
  }

  async function openFile(path, row) {
    try {
      const data = await api('/api/workspace/file?path=' + encodeURIComponent(path));
      state.file = {
        path: data.path,
        sha256: data.sha256,
        binary: data.binary,
        truncated: data.truncated,
        size: data.size,
      };
      state.dirty = false;
      dom.modalTitle.textContent = data.binary ? '鏂囦欢锛堜笉鍙紪杈戯級' : '缂栬緫鏂囦欢';
      dom.modalPath.textContent = data.path + ' 路 ' + fmtBytes(data.size);
      dom.editor.value = data.binary ? '' : (data.content || '');
      dom.editor.disabled = Boolean(data.binary);
      dom.btnSaveFile.disabled = Boolean(data.binary || data.truncated);
      if (data.binary) {
        showNotice(data.message || '浜岃繘鍒舵枃浠舵棤娉曚互鏂囨湰鏂瑰紡棰勮銆', 'error');
      } else if (data.truncated) {
        showNotice('鏂囦欢瓒呰繃 512 KB锛屼粎鏄剧ず鍓?512 KB锛涗负閬垮厤鐮村潖鍐呭锛屽凡绂佺敤淇濆瓨銆', 'error');
      } else {
        showNotice('');
      }
      dom.modal.classList.remove('hidden');
      dom.modal.querySelector('.modal').style.display = 'flex';
      Array.from(document.querySelectorAll('.tree-row.active')).forEach((node) => node.classList.remove('active'));
      if (row) row.classList.add('active');
      dom.editor.focus();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  function closeModal() {
    if (state.dirty && !window.confirm('鏂囦欢鏈夋湭淇濆瓨鐨勪慨鏀癸紝纭畾鍏抽棴鍚楋紵')) return;
    dom.modal.classList.add('hidden');
    state.file = null;
    state.dirty = false;
    Array.from(document.querySelectorAll('.tree-row.active')).forEach((node) => node.classList.remove('active'));
  }

  async function saveFile() {
    const file = state.file;
    if (!file || file.binary || file.truncated) return;
    dom.btnSaveFile.disabled = true;
    try {
      const result = await api('/api/workspace/save', {
        method: 'POST',
        body: JSON.stringify({
          path: file.path,
          content: dom.editor.value,
          expected_sha256: file.sha256 || null,
        }),
      });
      file.sha256 = result.sha256;
      file.size = result.size;
      state.dirty = false;
      showNotice('');
      toast((result.created ? '宸插垱寤?' : '宸蹭繚瀛?') + result.path, 'ok');
      refreshTreeSoft();
    } catch (err) {
      if (err.status === 409) {
        showNotice(err.message, 'error', {
          label: '閲嶆柊鍔犺浇',
          onClick: () => openFile(file.path, null),
        });
      } else {
        toast(err.message, 'error');
      }
    } finally {
      dom.btnSaveFile.disabled = Boolean(state.file && (state.file.binary || state.file.truncated));
    }
  }

  async function refreshTreeSoft() {
    try {
      const data = await api('/api/workspace/tree?path=.');
      dom.workspacePath.textContent = 'workspace/';
      const scrollPosition = dom.workspaceTree.scrollTop;
      dom.workspaceTree.innerHTML = '';
      dom.workspaceTree.append(buildTreeLevel(data.entries));
      dom.workspaceTree.scrollTop = scrollPosition;
    } catch (err) {
      /* the tree refreshes again on demand */
    }
  }

  // ------------------------------------------------------------------ composer
  function setMode(mode, options) {
    mode = 'fast';
    state.mode = mode;
    localStorage.setItem('localai.mode', mode);
    if (dom.modeSelect) {
      Array.from(dom.modeSelect.querySelectorAll('.mode')).forEach((button) => {
        const active = button.dataset.mode === mode;
        button.classList.toggle('active', active);
        button.setAttribute('aria-checked', active ? 'true' : 'false');
      });
    }
    if (!options || !options.silent) {
      updateMonitor();
    }
  }

  function autosize() {
    const input = dom.input;
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 220) + 'px';
  }

  async function sendTask() {
    const text = dom.input.value.trim();
    if (!text) {
      dom.input.focus();
      return;
    }
    if (state.busy) {
      toast('宸叉湁浠诲姟姝ｅ湪杩愯锛岃绛夊緟瀹屾垚鎴栧厛澶勭悊寰呭鎵规搷浣溿€', 'error');
      return;
    }
    dom.btnSend.disabled = true;
    try {
      await api('/api/chat', {
        method: 'POST',
        body: JSON.stringify({
          message: text,
          mode: 'fast',
          thinking: state.settings.thinking,
          thinking_budget_chars: state.settings.thinkingBudget,
          advisor: false,
          web: state.settings.web,
          temperature: state.settings.temperature,
          reasoning_effort: state.settings.effort,
          auto_approve: dom.autoApprove.checked,
          executor_max_tokens: state.settings.executorMax,
        }),
      });
      dom.input.value = '';
      autosize();
    } catch (err) {
      dom.btnSend.disabled = false;
      toast(err.message, 'error');
      if (err.status === 409) refreshHealth();
    }
  }

  async function resetSession() {
    if (!window.confirm('纭畾瑕佹竻绌哄綋鍓嶅璇濆巻鍙插苟閲嶇疆浼氳瘽鍚楋紵姝ゆ搷浣滀笉鍙挙閿€锛堜笉浼氬奖鍝嶇鐩樹笂鐨勬枃浠讹級銆')) return;
    try {
      const result = await api('/api/reset', { method: 'POST' });
      applySnapshot(result.snapshot);
      dom.messages.innerHTML = '';
      renderWelcome();
      toast('浼氳瘽宸查噸缃');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function abortPending() {
    if (!window.confirm('纭畾瑕佹嫆缁濇墍鏈夊緟瀹℃壒鎿嶄綔鍚楋紵姝ｅ湪杩愯鐨勪换鍔′細缁х画鎵ц锛堜絾鐩稿叧鎿嶄綔浼氳鎷掔粷锛夈€')) return;
    try {
      const result = await api('/api/task/abort', { method: 'POST' });
      toast(`宸叉嫆缁?${result.rejected} 涓緟瀹℃壒鎿嶄綔`);
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  // ------------------------------------------------------------------ settings
  function refreshLimitHint() {
    const executorCtx = state.limits.executor_n_ctx || state.limits.n_ctx || 65536;
    dom.setExecutorMax.max = String(Math.max(256, executorCtx - 256));
    dom.setHint.textContent = `涓婁笅鏂囷細${fmtNum(executorCtx)} tokens锛堣嚜鍔ㄦ帰娴嬶級銆備笂闄愯秺澶ц秺鎱紱瓒呭嚭鍙敤涓婁笅鏂囨椂浼氳嚜鍔ㄤ笅璋冦€傝缃涓嬩竴涓换鍔＄敓鏁堛€`;
  }

  function applySettingsToControls() {
    dom.setThinking.checked = Boolean(state.settings.thinking);
    dom.setThinkingBudget.value = String(state.settings.thinkingBudget ?? 2500);
    dom.setWeb.checked = state.settings.web !== false;
    dom.setTemperature.value = String(state.settings.temperature ?? 0.2);
    dom.setEffort.value = String(Math.max(0, ['off', 'low', 'high', 'xhigh'].indexOf(state.settings.effort || 'high')));
    dom.setShowReasoning.checked = Boolean(state.settings.showReasoning);
    dom.setExecutorMax.value = String(state.settings.executorMax);
    document.body.classList.toggle('hide-reasoning', !state.settings.showReasoning);
    refreshLimitHint();
  }

  function readSettingsFromControls(silent = false) {
    const executorCtx = state.limits.executor_n_ctx || state.limits.n_ctx || 65536;
    const clamp = (value, fallback, ctx) => {
      const max = Math.max(256, ctx - 256);
      const num = Number(value);
      if (!Number.isFinite(num)) return fallback;
      return Math.min(max, Math.max(256, Math.round(num)));
    };
    const tempValue = Number(dom.setTemperature.value);
    state.settings = {
      thinking: dom.setThinking.checked,
      thinkingBudget: Math.max(0, Math.min(50000, Number(dom.setThinkingBudget.value) || 0)),
      web: dom.setWeb.checked,
      temperature: Number.isFinite(tempValue) ? Math.max(0, Math.min(2, tempValue)) : DEFAULT_SETTINGS.temperature,
      effort: ['off', 'low', 'high', 'xhigh'][Number(dom.setEffort.value)] || 'high',
      showReasoning: dom.setShowReasoning.checked,
      executorMax: clamp(dom.setExecutorMax.value, DEFAULT_SETTINGS.executorMax, executorCtx),
    };
    localStorage.setItem('localai.settings.v2', JSON.stringify(state.settings));
    document.body.classList.toggle('hide-reasoning', !state.settings.showReasoning);
    applySettingsToControls();
    if (!silent) {
      const running = state.busy || (state.task && state.task.status === 'running');
      toast(running ? `璁剧疆宸蹭繚瀛橈紙娓╁害 ${state.settings.temperature}锛夛紝灏嗗湪涓嬩竴涓换鍔＄敓鏁` : `璁剧疆宸蹭繚瀛橈紙娓╁害 ${state.settings.temperature}锛`, running ? undefined : 'ok');
    }
  }

  function toggleSettings(force) {
    const show = typeof force === 'boolean' ? force : dom.settingsPop.classList.contains('hidden');
    if (show) {
      applySettingsToControls();
      dom.settingsPop.classList.remove('hidden');
    } else {
      dom.settingsPop.classList.add('hidden');
    }
  }

  // ------------------------------------------------------------------ history
  function fmtDate(ts) {
    if (!ts) return '鈥';
    return new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false });
  }

  async function openHistory() {
    dom.historyModal.classList.remove('hidden');
    await loadHistoryList();
  }

  function closeHistory() {
    dom.historyModal.classList.add('hidden');
  }

  async function openHistory(id) {
    dom.historyModal.classList.remove('hidden');
    await loadHistoryList();
    if (id) {
      const button = Array.from(dom.historyList.querySelectorAll('.history-item'))
        .find((node) => node.dataset.id === id);
      await selectHistory(id, button);
    }
  }

  async function renderHistoryPanel() {
    dom.historyPanelList.innerHTML = '';
    dom.historyPanelList.append(el('div', 'muted pad', '鍔犺浇涓€'));
    try {
      const data = await api('/api/history');
      const sessions = data.sessions || [];
      dom.historyPanelList.innerHTML = '';
      if (!sessions.length) {
        dom.historyPanelList.append(el('div', 'muted pad', '鏆傛棤鍘嗗彶浼氳瘽'));
        updatePanelBulk();
        return;
      }
      sessions.forEach((item) => {
        const row = el('div', 'history-item');
        row.dataset.id = item.id;
        const check = document.createElement('input');
        check.type = 'checkbox';
        check.className = 'h-check';
        check.checked = state.selectedHistory.has(item.id);
        check.addEventListener('click', (event) => event.stopPropagation());
        check.addEventListener('change', () => {
          if (check.checked) state.selectedHistory.add(item.id);
          else state.selectedHistory.delete(item.id);
          updatePanelBulk();
        });
        const body = el('div', 'h-body');
        body.append(el('span', 'h-title', item.title || '鏈懡鍚嶄細璇'));
        body.append(el('span', 'h-meta',
          `${fmtDate(item.updated_at)} 路 ${item.tasks || 0} 涓换鍔${item.live ? ' 路 褰撳墠' : ''}`));
        row.append(check, body);
        row.addEventListener('click', () => openHistory(item.id));
        dom.historyPanelList.append(row);
      });
      updatePanelBulk();
    } catch (err) {
      dom.historyPanelList.innerHTML = '';
      dom.historyPanelList.append(el('div', 'muted pad', '鍔犺浇澶辫触锛' + err.message));
      updatePanelBulk();
    }
  }

  function updatePanelBulk() {
    const count = state.selectedHistory.size;
    if (dom.btnPanelDeleteSelected) {
      dom.btnPanelDeleteSelected.disabled = count === 0;
      dom.btnPanelDeleteSelected.textContent = count ? `鍒犻櫎閫変腑 (${count})` : '鍒犻櫎閫変腑';
    }
    if (dom.historyPanelSelectAll) {
      const rows = Array.from(dom.historyPanelList.querySelectorAll('.history-item'));
      dom.historyPanelSelectAll.checked = rows.length > 0 && rows.every((row) => state.selectedHistory.has(row.dataset.id));
    }
  }

  function togglePanelSelectAll() {
    const rows = Array.from(dom.historyPanelList.querySelectorAll('.history-item'));
    const selectAll = dom.historyPanelSelectAll.checked;
    rows.forEach((row) => {
      if (selectAll) state.selectedHistory.add(row.dataset.id);
      else state.selectedHistory.delete(row.dataset.id);
      const box = row.querySelector('.h-check');
      if (box) box.checked = selectAll;
    });
    dom.historyPanelSelectAll.checked = selectAll;
    updatePanelBulk();
  }

  function openWorkspace() {
    dom.workspaceModal.classList.remove('hidden');
    loadRootTree();
  }

  function closeWorkspace() {
    dom.workspaceModal.classList.add('hidden');
  }

  async function loadHistoryList() {
    dom.historyList.innerHTML = '';
    dom.historyList.append(el('div', 'muted pad', '鍔犺浇涓€'));
    try {
      const data = await api('/api/history');
      const sessions = data.sessions || [];
      dom.historyList.innerHTML = '';
      if (!sessions.length) {
        dom.historyList.append(el('div', 'muted pad', '鏆傛棤鍘嗗彶浼氳瘽'));
        return;
      }
      sessions.forEach((item) => {
        const row = el('div', 'history-item');
        row.dataset.id = item.id;
        const check = document.createElement('input');
        check.type = 'checkbox';
        check.className = 'h-check';
        check.checked = state.selectedHistory.has(item.id);
        check.addEventListener('click', (event) => event.stopPropagation());
        check.addEventListener('change', () => {
          if (check.checked) state.selectedHistory.add(item.id);
          else state.selectedHistory.delete(item.id);
          updateHistoryBulk();
        });
        const body = el('div', 'h-body');
        body.append(el('span', 'h-title', item.title || '鏈懡鍚嶄細璇'));
        body.append(el('span', 'h-meta',
          `${fmtDate(item.updated_at)} 路 ${item.tasks || 0} 涓换鍔${item.live ? ' 路 褰撳墠' : ''}`));
        row.append(check, body);
        row.addEventListener('click', () => selectHistory(item.id, row));
        dom.historyList.append(row);
      });
      updateHistoryBulk();
    } catch (err) {
      dom.historyList.innerHTML = '';
      dom.historyList.append(el('div', 'muted pad', '鍔犺浇澶辫触锛' + err.message));
    }
  }

  async function selectHistory(id, button) {
    Array.from(dom.historyList.querySelectorAll('.history-item.active')).forEach((node) => node.classList.remove('active'));
    if (button) button.classList.add('active');
    dom.historyDetail.innerHTML = '';
    dom.historyDetail.append(el('div', 'muted pad', '鍔犺浇涓€'));
    try {
      const data = await api('/api/history/' + encodeURIComponent(id));
      const session = data.session || {};
      dom.historyDetail.innerHTML = '';
      const actions = el('div', 'history-actions');
      const restoreButton = el('button', 'btn primary small', '鎭㈠浼氳瘽');
      const deleteButton = el('button', 'btn danger small', '鍒犻櫎');
      actions.append(restoreButton, deleteButton);
      dom.historyDetail.append(actions);
      dom.historyDetail.append(el('div', 'set-hint',
        `${fmtDate(session.created_at)} 路 ${session.tasks || 0} 涓换鍔?路 ${(session.transcript || []).length} 鏉℃秷鎭`));
      (session.transcript || []).forEach((item) => {
        const role = ['user', 'agent', 'plan', 'error', 'system'].includes(item.role) ? item.role : 'system';
        const box = el('div', 'history-msg ' + role);
        box.append(el('span', 'h-role', role));
        if (role === 'agent' || role === 'plan') {
          box.insertAdjacentHTML('beforeend', renderMarkdown(item.text || ''));
        } else {
          box.append(document.createTextNode(item.text || ''));
        }
        dom.historyDetail.append(box);
      });
      restoreButton.addEventListener('click', () => restoreHistory(id));
      deleteButton.addEventListener('click', () => deleteHistory(id));
    } catch (err) {
      dom.historyDetail.innerHTML = '';
      dom.historyDetail.append(el('div', 'muted pad', '鍔犺浇澶辫触锛' + err.message));
    }
  }

  async function restoreHistory(id) {
    try {
      const result = await api(`/api/history/${encodeURIComponent(id)}/restore`, { method: 'POST' });
      if (result && result.snapshot) applySnapshot(result.snapshot);
      closeHistory();
      toast('宸叉仮澶嶅巻鍙蹭細璇濓紝鍙互缁х画瀵硅瘽', 'ok');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function deleteHistory(id) {
    if (!window.confirm('鍒犻櫎杩欐潯鍘嗗彶浼氳瘽锛熸鎿嶄綔涓嶅彲鎭㈠銆')) return;
    try {
      await api('/api/history/' + encodeURIComponent(id), { method: 'DELETE' });
      dom.historyDetail.innerHTML = '';
      dom.historyDetail.append(el('div', 'muted pad', '閫夋嫨宸︿晶浼氳瘽鏌ョ湅'));
      await loadHistoryList();
      toast('宸插垹闄ゅ巻鍙蹭細璇');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  function updateHistoryBulk() {
    const count = state.selectedHistory.size;
    dom.btnHistoryDeleteSelected.disabled = count === 0;
    dom.btnHistoryDeleteSelected.textContent = count ? `鍒犻櫎閫変腑 (${count})` : '鍒犻櫎閫変腑';
    const rows = Array.from(dom.historyList.querySelectorAll('.history-item'));
    const allChecked = rows.length > 0 && rows.every((row) => state.selectedHistory.has(row.dataset.id));
    dom.btnHistorySelectAll.dataset.all = allChecked ? '1' : '0';
    dom.btnHistorySelectAll.textContent = allChecked ? '鍙栨秷鍏ㄩ€' : '鍏ㄩ€';
  }

  function toggleSelectAllHistory() {
    const rows = Array.from(dom.historyList.querySelectorAll('.history-item'));
    const allChecked = dom.btnHistorySelectAll.dataset.all === '1';
    rows.forEach((row) => {
      if (allChecked) state.selectedHistory.delete(row.dataset.id);
      else state.selectedHistory.add(row.dataset.id);
      const box = row.querySelector('.h-check');
      if (box) box.checked = !allChecked;
    });
    updateHistoryBulk();
  }

  async function deleteSelectedHistory() {
    const ids = Array.from(state.selectedHistory);
    if (!ids.length) return;
    if (!window.confirm(`鍒犻櫎閫変腑鐨?${ids.length} 鏉″巻鍙蹭細璇濓紵姝ゆ搷浣滀笉鍙仮澶嶃€`)) return;
    try {
      const result = await api('/api/history/batch-delete', {
        method: 'POST',
        body: JSON.stringify({ ids }),
      });
      const skipped = (result.skipped || []).length;
      toast(`宸插垹闄?${(result.deleted || []).length} 鏉` +
        (skipped ? `锛岃烦杩?${skipped} 鏉★紙鍚綋鍓嶄細璇濓級` : ''), 'ok');
      state.selectedHistory.clear();
      dom.historyDetail.innerHTML = '';
      dom.historyDetail.append(el('div', 'muted pad', '閫夋嫨宸︿晶浼氳瘽鏌ョ湅'));
      await loadHistoryList();
      renderHistoryPanel();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  // ------------------------------------------------------------------ bindings
  function bindUi() {
    const modelPill = document.querySelector('.pill[data-role="executor"]');
    if (modelPill) {
      modelPill.setAttribute('role', 'button');
      modelPill.setAttribute('tabindex', '0');
      modelPill.addEventListener('click', toggleExecutorModel);
      modelPill.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); toggleExecutorModel(); }
      });
    }
    dom.btnSend.addEventListener('click', sendTask);
    dom.btnStop.addEventListener('click', async () => {
      dom.btnStop.disabled = true;
      try {
        await api('/api/cancel', { method: 'POST' });
        toast('宸茶姹傚仠姝紝绛夊緟褰撳墠姝ラ缁撴潫鈥');
      } catch (err) {
        toast(err.message, 'error');
      } finally {
        dom.btnStop.disabled = false;
      }
    });
    dom.btnReset.addEventListener('click', resetSession);
    dom.btnAbort.addEventListener('click', abortPending);
    dom.btnRefreshHistory.addEventListener('click', renderHistoryPanel);
    dom.historyPanelSelectAll.addEventListener('change', togglePanelSelectAll);
    dom.btnPanelDeleteSelected.addEventListener('click', deleteSelectedHistory);
    dom.btnPanels.addEventListener('click', () => dom.layout.classList.toggle('panels-open'));
    dom.btnWorkspace.addEventListener('click', openWorkspace);
    dom.btnWorkspaceRefresh.addEventListener('click', loadRootTree);
    dom.btnWorkspaceClose.addEventListener('click', closeWorkspace);
    dom.workspaceModal.addEventListener('click', (event) => {
      if (event.target === dom.workspaceModal) closeWorkspace();
    });

    dom.btnSettings.addEventListener('click', (event) => {
      event.stopPropagation();
      toggleSettings();
    });
    dom.settingsPop.addEventListener('click', (event) => event.stopPropagation());
    dom.btnSaveSettings.addEventListener('click', () => readSettingsFromControls(false));
    dom.settingsPop.querySelectorAll('input, select').forEach((node) => {
      node.addEventListener('change', () => readSettingsFromControls(true));
    });
    dom.btnCloseSettings.addEventListener('click', () => toggleSettings(false));
    document.addEventListener('click', () => toggleSettings(false));

    dom.input.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        sendTask();
      }
    });
    dom.input.addEventListener('input', () => {
      autosize();
      updateInputMeter();
    });

    dom.autoApprove.addEventListener('change', () => {
      if (dom.autoApprove.checked) {
        const ok = window.confirm(
          '鈿?鏈浠诲姟灏嗚嚜鍔ㄦ壒鍑嗘墍鏈夋枃浠跺啓鍏ヤ笌 Shell 鍛戒护锛屼笉鍐嶉€愭璇㈤棶銆俓n\n'
          + '鈥?浠嶄粎闄?C:\\LocalAI\\workspace 鍐匼n'
          + '鈥?姣忔鑷姩鎵瑰噯鍐欏叆 logs\\auto_approve.log\n'
          + '鈥?浠诲姟缁撴潫鍚庤嚜鍔ㄥけ鏁圽n\n纭畾寮€鍚悧锛',
        );
        if (!ok) {
          dom.autoApprove.checked = false;
          return;
        }
      }
      dom.autoApprove.closest('.auto-toggle').classList.toggle('armed', dom.autoApprove.checked);
      dom.autoApproveBanner.classList.toggle('hidden', !dom.autoApprove.checked);
    });

    dom.btnHistory.addEventListener('click', openHistory);
    dom.btnHistoryClose.addEventListener('click', closeHistory);
    dom.btnHistoryRefresh.addEventListener('click', loadHistoryList);
    dom.btnHistorySelectAll.addEventListener('click', toggleSelectAllHistory);
    dom.btnHistoryDeleteSelected.addEventListener('click', deleteSelectedHistory);
    dom.historyModal.addEventListener('click', (event) => {
      if (event.target === dom.historyModal) closeHistory();
    });

    if (dom.modeSelect) {
      dom.modeSelect.addEventListener('click', (event) => {
        const button = event.target.closest('.mode');
        if (!button || button.disabled) return;
        setMode(button.dataset.mode);
      });
    }

    dom.messages.addEventListener('click', async (event) => {
      const copy = event.target.closest('[data-action="copy-code"]');
      if (!copy) return;
      const block = copy.closest('.code-block');
      const pre = block && block.querySelector('pre');
      if (!pre) return;
      const text = pre.innerText;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(text);
        } else {
          const area = document.createElement('textarea');
          area.value = text;
          area.style.position = 'fixed';
          area.style.opacity = '0';
          document.body.append(area);
          area.select();
          document.execCommand('copy');
          area.remove();
        }
        copy.textContent = '宸插鍒';
        setTimeout(() => { copy.textContent = '澶嶅埗'; }, 1500);
      } catch (err) {
        toast('澶嶅埗澶辫触锛岃鎵嬪姩閫夋嫨鏂囨湰銆', 'error');
      }
    });

    dom.btnCloseModal.addEventListener('click', closeModal);
    dom.modal.addEventListener('click', (event) => {
      if (event.target === dom.modal) closeModal();
    });
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && !dom.modal.classList.contains('hidden')) closeModal();
      if (event.key === 'Escape' && !dom.settingsPop.classList.contains('hidden')) toggleSettings(false);
      if (event.key === 'Escape' && !dom.historyModal.classList.contains('hidden')) closeHistory();
      if (event.key === 'Escape' && !dom.workspaceModal.classList.contains('hidden')) closeWorkspace();
    });
    dom.btnSaveFile.addEventListener('click', saveFile);
    dom.editor.addEventListener('input', () => { state.dirty = true; });
    dom.editor.addEventListener('keydown', (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        event.preventDefault();
        saveFile();
      }
    });

    window.addEventListener('beforeunload', (event) => {
      if (state.dirty) {
        event.preventDefault();
        event.returnValue = '';
      }
    });
  }

  function init() {
    bindUi();
    applySettingsToControls();
    updateInputMeter();
    setMode(state.mode, { silent: true });
    autosize();
    updateMonitor();
    renderWelcome();
    renderHistoryPanel();
    refreshHealth();    connectWS();

    setInterval(() => {
      if (state.ws && state.ws.readyState === WebSocket.OPEN) {
        try { state.ws.send(JSON.stringify({ type: 'ping' })); } catch (err) { /* ignore */ }
      }
    }, 20000);
    setInterval(refreshHealth, 20000);
    setInterval(updateElapsed, 1000);
    setTimeout(() => {
      if (!state.gotSnapshot) {
        setConn('offline', '鏈繛鎺');
        dom.composerStatus.textContent = '鏃犳硶杩炴帴 WebSocket锛岃纭鍚庣鏄惁杩愯銆';
      }
    }, 4000);
  }

  document.addEventListener('DOMContentLoaded', init);
})();
