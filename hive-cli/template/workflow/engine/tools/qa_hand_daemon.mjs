#!/usr/bin/env node
// qa_hand_daemon.mjs · 真窗口的驱动（Playwright）。只做两件事：照 qa-hand 发来的一步去点 / 填 / 传，再把页面量一遍发回去。
// 判不判、拦不拦都在 qa-hand（Python）里，这里不带规则。只有一样例外：文案目录的比对在这里做（QA_I18N），因为目录和键不能进黑盒屋，
// 而会话要当场看到线索；比出来的只是「屏幕上这段字是个裸键 / 是另一种语言的文案」，报不报还是 qa-hand 说了算。起它的是 qa-inc.py：
//   QA_HAND_DIR  状态目录，起好后把端口写进 <目录>/port          QA_VIEWPORT  1280x800，每步前核一次、被撑大就改回去
//   QA_ELECTRON  Electron 入口（给了就走 _electron.launch；先清掉宿主留下的 ELECTRON_RUN_AS_NODE · ELECTRON_RENDERER_URL，APP_TMP 取 realpath）
//     QA_ELECTRON_EXE 可执行文件（空 = 照入口所在包解析 electron）· QA_ELECTRON_ARGS 加在入口前的参数（JSON 数组）· QA_ELECTRON_CWD 起它的目录（空 = 入口所在包）
//     QA_REPO 往上找 package.json 到这为止
//   QA_APP       装好的桌面端 app 的可执行文件（Electron 打的包，自带界面）：给了就起它、不带入口，QA_ELECTRON_ARGS 照加；QA_ELECTRON · QA_ELECTRON_EXE 不看。
//     首窗出来以后核它的数据目录在不在 APP_TMP 下面，不在就关掉它、退出（退出码 4）
//   QA_HEADLESS  默认无头运行；专用测试桌面或有人要求看窗口时才显式设为 0
//   QA_CDP       已开着的 Chromium 的 CDP 地址，连接后只在独立上下文里打开 QA_URL；没配地址时只认唯一的网页
//   QA_RESET_DIRS 换人（reset）时要清掉的目录（JSON 数组，只认 $APP_TMP 下面的）：给了，Electron 下 reset = 关应用、清这些目录、重起
//   QA_I18N      文案目录（qa-inc.py 在屋外读好的一份 JSON：{keys: [键…], values: {语言: [文案…]}}）；没给就不比
//   QA_RECORD_VIDEO  1 = 在本轮手目录 video/ 下录 WebM。缺少录制能力仍照常测。
//   QA_SHOTS     截图只许存在这个目录里（没给 = <状态目录>/shots）；别的路径一概不写
//   QA_CLOSE_MS  收工时好好关窗最多等多久（默认 10000 毫秒），到点照 pid 强杀      QA_MEASURE_MS  量一遍页面最多等多久（默认 15000），到点算页面卡死
// 测试账号的口令：起它的 qa-inc.py 放在 <状态目录>/secrets.json（{别名: 口令}），这里起来就读进内存、把文件删掉——黑盒会话和手都碰不到。
//   type 带 secret（别名）的由这里换成口令、只许填进口令框（<input type=password>）；回给手的每一份应答里出现口令的一律盖成〔口令〕
// 收工（quit，或自己收到 TERM / HUP / INT）：先关窗，关不掉就强杀受测的 Electron，然后才应答、退出。Electron 的 pid 起来就记在 <状态目录>/electron.pid，
// 驱动自己被杀掉来不及收时，由起它的 qa-inc.py 照这个 pid 兜底。
// 录制时另记 take（本次走格）、video、ms（从接到窗口算起）、shot（截图名）。
// 每一步记一行在 <状态目录>/driver-ops.jsonl（也打到标准输出）：{t, op, tok, id}。tok 是手随每一步带来的记号，手那头也记了一份（hand-ops.jsonl）：
// 起它的 qa-inc.py 收尾时对账，驱动记了而手没记的 = 有人不经 ./qa-hand 直接打了这个口。不认的 op 一概拒掉（以前不认的也照量一遍；goto 手从来不用，只在 QA_TEST_HOOKS=1 的自测里留着）。
// playwright 用受测项目自己装的（playwright 或 @playwright/test）：先照本文件的位置找，找不到照当前目录找。
// 14.3.0：对 Chromium 真窗口（QA_URL）和一个 Electron 小应用（QA_ELECTRON，带启动画面换主窗口）跑通过。
// 14.3.5：Electron 只跟可见的顶层窗（后台隐藏窗、子视图不跟），这条只对假 playwright 测过。
// 14.3.9：原生对话框的桩、换人时重起应用、重起以后的跟窗（启动画面换主窗、后台隐藏窗、子视图、新开的窗）在真 Electron 上跑过。
// 14.3.7：收工在真 Electron 上跑过：关得掉的；关窗时弹同步原生确认框、close() 回不来的（到点照 pid 强杀）。
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { createInterface } from "node:readline";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

const headless = process.env.QA_HEADLESS !== "0";
if (headless) delete process.env.PWDEBUG; // Playwright 导入时就会读取它，Inspector 本身也会开窗口
const DIR = process.env.QA_HAND_DIR || ".hand";
const SHOTS = path.resolve(process.env.QA_SHOTS || path.join(DIR, "shots"));
const OPS = new Set(["look", "shot", "click", "dblclick", "rclick", "hover", "drag", "type", "press", "upload", "answer", "save-origin", "back-origin", "reset", ...(process.env.QA_TEST_HOOKS === "1" ? ["goto"] : [])]);
const [W, H] = (process.env.QA_VIEWPORT || "1280x800").split("x").map(Number);
const STEP_MS = 8000, MEASURE_MS = Number(process.env.QA_MEASURE_MS || 15000);
const QUIET_MS = 400, CALM_MS = 3000; // 动作之后：DOM 这么久没有变动才算静下来（盖得住常见的输入防抖），最多等这么久
const SECRETS = (() => { // 见文件头：读进来就删
  const f = path.join(DIR, "secrets.json");
  try { return new Map(Object.entries(JSON.parse(fs.readFileSync(f, "utf8"))).filter(([, v]) => typeof v === "string" && v)); }
  catch { return new Map(); }
  finally { try { fs.unlinkSync(f); } catch {} }
})();
const WORDS = [...SECRETS.values()].filter((w) => w.length >= 4).sort((a, b) => b.length - a.length); // 太短的不盖：会把正常的字也盖掉
const veil = (o) => !WORDS.length ? o : typeof o === "string" ? WORDS.reduce((t, w) => t.split(w).join("〔口令〕"), o)
  : Array.isArray(o) ? o.map(veil) : o && typeof o === "object" ? Object.fromEntries(Object.entries(o).map(([k, v]) => [k, veil(v)])) : o;

// playwright 或 @playwright/test 都行（后者同样导出 chromium 和 _electron）：各先照本文件的位置 import，再照当前目录解析
let pw, packageName;
for (const pkg of ["playwright", "@playwright/test"]) {
  pw = await import(pkg).catch(() => import(pathToFileURL(createRequire(path.join(process.cwd(), "x")).resolve(pkg)).href)).catch(() => null);
  if (pw) { packageName = pkg; break; }
}
if (!pw) {
  console.error("qa-hand: 找不到 playwright 或 @playwright/test：在受测项目里装其一（npm i -D playwright），或把 [blackbox] node_dir 指到装了它的目录");
  process.exit(2);
}
pw = pw.default ?? pw;

// Electron 装在哪个包：从入口所在目录往上找最近的 package.json（不出仓根），照它解析 electron 的可执行文件。
// pnpm monorepo 里 electron 多装在桌面端子包，不在仓根；找不到就不传 executablePath，照 playwright 的默认找法
function electronHome(entry) {
  const top = path.resolve(process.env.QA_REPO || process.cwd());
  let dir = path.resolve(entry);
  if (!fs.existsSync(dir) || !fs.statSync(dir).isDirectory()) dir = path.dirname(dir);
  for (let up = ""; up !== dir && (dir === top || dir.startsWith(top.replace(/\/?$/, path.sep))); up = dir, dir = path.dirname(dir)) {
    const pj = path.join(dir, "package.json");
    if (!fs.existsSync(pj)) continue;
    let exe;
    try {
      exe = createRequire(pj)("electron");
    } catch {}
    return { dir, exe: typeof exe === "string" ? exe : undefined };
  }
  return {};
}

const nap = (ms) => new Promise((r) => setTimeout(r, ms));
// 页面卡死（主线程死循环）时，进页面的每一句（evaluate · count）都永远不回来，驱动的队列跟着堵死：凡是进页面的调用都限时，到点当成没成
const within = (pr, ms) => {
  let t;
  return Promise.race([Promise.resolve(pr), new Promise((_, no) => (t = setTimeout(() => no(new Error(`页面 ${ms / 1000} 秒没应`)), ms)))]).finally(() => clearTimeout(t));
};
// 每个受测窗口各有自己的 WebM 和计时起点。异步取路径，不占操作队列。
const videoDir = path.resolve(DIR, "video"), clips = new WeakMap();
let record = process.env.QA_RECORD_VIDEO === "1", take = "";
function noVideo() {
  console.error("qa-hand: 录像不可用，保留截图");
  try { fs.writeFileSync(path.join(DIR, "video.failed"), "录像不可用\n"); } catch {}
}
// 有的 Playwright 在首窗启动后才发现没有 ffmpeg，第一步就会卡住。先核本机该版自带的编码器，不下载。
function canRecord() {
  try {
    const here = createRequire(import.meta.url), project = createRequire(path.join(process.cwd(), "x"));
    let entry;
    try { entry = here.resolve(packageName); } catch { entry = project.resolve(packageName); }
    const core = createRequire(createRequire(entry).resolve("playwright")).resolve("playwright-core/package.json");
    const { browsers } = JSON.parse(fs.readFileSync(path.join(path.dirname(core), "browsers.json"), "utf8"));
    const revision = browsers.find(b => b.name === "ffmpeg").revision;
    let dir = path.dirname(pw.chromium.executablePath());
    while (dir !== path.dirname(dir) && !/^chromium-\d+$/.test(path.basename(dir))) dir = path.dirname(dir);
    if (path.dirname(dir) === dir) return false;
    const binary = { darwin: "ffmpeg-mac", linux: "ffmpeg-linux", win32: "ffmpeg-win64.exe" }[process.platform];
    const encoder = path.join(path.dirname(dir), "ffmpeg-" + revision, binary);
    fs.mkdirSync(videoDir, { recursive: true });
    const check = fs.mkdtempSync(path.join(videoDir, ".check-"));
    fs.rmdirSync(check);
    return spawnSync(encoder, ["-version"], { timeout: 1500, killSignal: "SIGKILL", stdio: "ignore" }).status === 0;
  } catch { return false; }
}
if (record && !canRecord()) { record = false; noVideo(); }

async function withVideo(start) {
  if (!record) return start({});
  try {
    return await start({ recordVideo: { dir: videoDir, size: { width: W, height: H } } });
  } catch (e) {
    // 启动应用本身的错误原样报，避免把它误当录制失败又起一遍。
    if (!/ffmpeg|recordVideo|video recording|video recorder|[\\/]video\b/i.test(String(e))) throw e;
    record = false;
    noVideo();
    return start({});
  }
}
function capture(p) {
  if (!record) return;
  try {
    const v = p.video(), start = Date.now();
    if (!v) return noVideo();
    v.path().then(file => clips.set(p, { file, start })).catch(noVideo);
  } catch { noVideo(); }
}
function timestamp(c) {
  if (typeof c.take === "string") take = c.take;
  const clip = clips.get(page);
  return clip ? { take, video: path.basename(clip.file), ms: Math.max(0, Date.now() - clip.start),
    ...(c.op === "shot" ? { shot: path.basename(String(c.path)) } : {}) } : {};
}

const errors = []; // 只收应用自己的错：页面抛错 · 渲染进程崩 / 卡死 · HTTP 5xx（watch 里听来的）；手的操作没成走 op_error
const said = new Set(), consoles = []; // console 的 error 级：单算一类线索（应用的错误边界接住的渲染异常只会打在这），同一句话只报一回
const flying = new WeakMap(); // 页 → 还没回来的 xhr / fetch（什么时候发的）
// 网页自己的弹框（alert · confirm · prompt · 离开页面的确认）在元素树里看不见：记下来随下一份快照回给手，照预约的回（answer 确定 = 接受），没预约的一律取消
const jsAnswers = [], natives = []; // 预约的回答 · 这一步里弹过的对话框（网页的在这攒着，主进程的每步去取）
const crashed = new WeakSet(), hung = new WeakSet(), watched = new WeakSet(); // 渲染进程崩过的页（它上面什么都做不了了）· 量的时候到点没应的页（卡死了）· 挂过监听的页
const watch = (p) => { // 开页面之前就挂上：页面一载入就抛的错、打的 console error 别漏了
  if (watched.has(p)) return;
  watched.add(p);
  capture(p);
  p.on("pageerror", (e) => errors.push({ type: "pageerror", msg: String(e.message || e) }));
  p.on("crash", () => { crashed.add(p); errors.push({ type: "crash", msg: "渲染进程崩了" }); });
  p.on("response", (r) => r.status() >= 500 && errors.push({ type: `http ${r.status()}`, msg: new URL(r.url()).pathname }));
  const ajax = (r) => /^(xhr|fetch)$/.test(r.resourceType());
  p.on("request", (r) => ajax(r) && (flying.get(p) ?? flying.set(p, new Map()).get(p)).set(r, Date.now()));
  for (const ev of ["requestfinished", "requestfailed"]) p.on(ev, (r) => flying.get(p)?.delete(r));
  p.on("dialog", (d) => {
    if (d.type() === "beforeunload") return void d.accept().catch(() => {}); // 离开页面的确认：放行（没挂监听时 Playwright 也是放行）。拦下的话换人、退回原页的跳转都走不了
    // Electron 把网页的 alert / confirm 转给主进程的 dialog.showMessageBox：那边的桩已经回了、也记了，这里不记第二遍，预约的回答也不在这用；只兜底放掉还挂着的
    if (app) return void setTimeout(() => d.dismiss().catch(() => {}), 300);
    const want = jsAnswers.shift(), yes = want !== undefined && /^(确定|确认|好|是|ok|yes|accept|ja|1)$/i.test(String(want));
    natives.push({ kind: "js", type: d.type(), message: d.message(), answered: yes ? "确定" : "取消", booked: want !== undefined });
    (yes ? d.accept() : d.dismiss()).catch(() => {});
  });
  p.on("console", (m) => {
    const t = m.type() === "error" ? m.text().trim().replace(/\s+/g, " ").slice(0, 300) : "";
    if (t && !said.has(t)) { said.add(t); consoles.push(t); }
  });
};
// 文案目录：屏幕上一段字整段等于某个键 = 裸键；界面是 A 语言，这段字只在 B 语言的文案里 = 残留 B 语言。种子数据、用户数据不在目录里，不会中
const I18N = (() => {
  try {
    const c = JSON.parse(fs.readFileSync(process.env.QA_I18N, "utf8"));
    return { keys: new Set(c.keys), values: Object.entries(c.values).map(([lang, v]) => ({ lang, set: new Set(v) })) };
  } catch { return null; }
})();
const primary = (l) => String(l || "").toLowerCase().split(/[-_]/)[0];
function i18nOf(snap, lang) {
  const ui = primary(lang || snap.lang), mine = I18N.values.filter((v) => primary(v.lang) === ui), out = [], seen = new Set();
  for (const raw of [...snap.texts, ...(snap.labels ?? [])]) {
    const t = raw.trim().replace(/\s+/g, " ");
    if (!t || seen.has(t)) continue;
    seen.add(t);
    if (mine.some((v) => v.set.has(t))) continue; // 就是这种语言自己的文案
    const other = mine.length ? I18N.values.find((v) => !mine.includes(v) && v.set.has(t)) : null; // 界面语言在目录里对不上号：残留语种不判，只认裸键
    if (I18N.keys.has(t)) out.push({ kind: "key", text: t });
    else if (other) out.push({ kind: "lang", text: t, lang: other.lang });
    if (out.length >= 30) break;
  }
  return out;
}
const mask = (u) => (u.startsWith("file:") ? "file:" + u.split(/[?#]/)[0].split("/").pop() + u.slice(u.split(/[?#]/)[0].length) : u); // 跟 MEASURE 里一样：本地文件只留文件名
let app, appProc, browser, page, home, cdpContext; // appProc：受测 Electron 的进程，起来时就留一份——应用退了以后再问 app.process()，Playwright 会抛
const homes = new Map(); // 每个窗口头一回载好的地址：清登录态后回它
// 新开的窗口 / 标签页（启动画面换成主窗口、点出来的弹出窗）：手跟到最新开的那个；它关了回到还开着的最后一个。
// Electron 只跟看得见的独立顶层 BrowserWindow：后台 show:false 窗（离线渲染、PDF 光栅化）和挂在已有窗里的 WebContentsView / BrowserView 都不跟
const winPages = new Map(); // Electron：顶层 BrowserWindow.id -> 页面
const hidden = new Set(); // 当时还看不见的：等 ready-to-show 的新窗，或一直藏着的后台窗；每步前再核一次，显出来了就跟
const winId = async (p, any) => {
  const bw = await app.browserWindow(p).catch(() => null);
  return bw ? bw.evaluate((w, any) => (w && !w.isDestroyed() && (any || w.isVisible()) ? w.id : null), any).catch(() => null) : null;
};
const pages = () => (app ? [...winPages.values()] : page.context().pages()).filter((p) => !p.isClosed() && !p.url().startsWith("devtools:"));
const follow = (p, id) => {
  winPages.set(id, p);
  homes.set(p, p.url());
  p.on("close", () => {
    if (winPages.get(id) === p) winPages.delete(id);
    if (page === p) page = pages().at(-1) ?? page;
  });
};
const settle = async (p) => { // 核一个页面：新的可见顶层窗就跟过去，还看不见的留着下回再核，子视图丢开
  hidden.delete(p);
  if (p.isClosed() || p.url().startsWith("devtools:")) return;
  const id = await winId(p);
  if (!id) return void hidden.add(p);
  if (winPages.has(id)) return;
  follow(p, id);
  watch(p);
  page = p;
};

// 主进程的原生对话框（选文件、存文件、确认框、报错框）在元素树里看不见，没人点它应用就卡在那。给它们打桩：
// 弹了什么记下来（随下一份快照回给手），有预约的回答照预约回（upload 预约下一次选文件选哪个，answer 预约确认框按哪个钮），没有就回安全的那个（取消）。
// 应用是在调用那一刻才去取 dialog 上的方法，桩才生效；模块载入时就把方法另存一份的应用，桩换不到。
const STUB = ({ dialog }) => {
  const g = globalThis;
  g.__qaDialogs ??= [];
  g.__qaAnswers ??= { open: [], message: [] };
  if (dialog.__qa) return;
  dialog.__qa = true;
  const base = (p) => String(p).split(/[\\/]/).pop();
  const opt = (a) => [...a].reverse().find((x) => x && typeof x === "object" && typeof x.getBounds !== "function") ?? {}; // 参数是 ([窗口, ]选项)
  const open = (o) => {
    const files = g.__qaAnswers.open.shift();
    g.__qaDialogs.push({ kind: "open", title: String(o.title || o.message || o.buttonLabel || ""), answered: files ? files.map(base) : null });
    return files;
  };
  const save = (o) => void g.__qaDialogs.push({ kind: "save", title: String(o.title || o.message || ""), name: o.defaultPath ? base(o.defaultPath) : "" });
  const message = (o) => {
    const buttons = o.buttons?.length ? o.buttons.map(String) : ["OK"], want = g.__qaAnswers.message.shift();
    let i = want === undefined ? -1 : /^\d+$/.test(want) ? Number(want) - 1 : buttons.indexOf(want), miss = false;
    if (want !== undefined && i < 0) i = buttons.findIndex((b) => b.includes(want));
    const web = buttons[0] === "OK" && (buttons.length === 1 || (buttons.length === 2 && buttons[1] === "Cancel")); // 网页的 alert / confirm 转过来的：钮固定是英文的 OK / Cancel，会话多半照「确定」「取消」说
    if (want !== undefined && i < 0 && web) i = /^(确定|确认|好|是|ok|yes|accept|ja)$/i.test(want) ? 0 : /^(取消|否|不|cancel|no|nein|dismiss)$/i.test(want) ? buttons.length - 1 : -1;
    if (want !== undefined && !(i >= 0 && i < buttons.length)) [i, miss] = [-1, true];
    const booked = i >= 0;
    if (!booked) i = Number.isInteger(o.cancelId) ? o.cancelId : Math.max(0, buttons.findIndex((b) => /cancel|abbrechen|nein|^no$|取消|^否/i.test(b))); // 应用自己定的取消钮；没定就找字面像取消的，再不然第一个（Electron 自己也这么回）
    g.__qaDialogs.push({ kind: "message", title: String(o.title || ""), message: String(o.message || ""), detail: String(o.detail || ""), buttons, answered: buttons[i] ?? "", booked, ...(miss ? { miss: String(want) } : {}) });
    return i;
  };
  dialog.showOpenDialog = async (...a) => { const f = open(opt(a)); return f ? { canceled: false, filePaths: f } : { canceled: true, filePaths: [] }; };
  dialog.showOpenDialogSync = (...a) => open(opt(a));
  dialog.showSaveDialog = async (...a) => (save(opt(a)), { canceled: true, filePath: "" });
  dialog.showSaveDialogSync = (...a) => (save(opt(a)), ""); // 取消：Electron 回的是空串
  dialog.showMessageBox = async (...a) => ({ response: message(opt(a)), checkboxChecked: false });
  dialog.showMessageBoxSync = (...a) => message(opt(a));
  dialog.showErrorBox = (title, content) => void g.__qaDialogs.push({ kind: "error", title: String(title), message: String(content) });
};

// 装好的包（QA_APP）：数据目录（userData · sessionData）要在这一轮的临时目录（APP_TMP）里。应用自己另定到别处的（读环境变量、搬旧目录），
// 接着测点的就是这台机器上的真数据：关掉它、说清楚、驱动退出——起它的 qa-inc.py 这一轮不测；测到一半换人重起时这样，会话也就停了
async function sealed() {
  const real = (d) => { try { return fs.realpathSync(d); } catch { return path.resolve(d); } };
  const tmp = real(process.env.APP_TMP || "/nonexistent-app-tmp");
  const dirs = (await app.evaluate(({ app: a }) => ["userData", "sessionData"].flatMap((k) => { try { return [a.getPath(k)]; } catch { return []; } })).catch(() => null)) || []; // sessionData 是 Electron 13 才有的
  const out = [...new Set(dirs.filter((d) => !(real(d) + path.sep).startsWith(tmp + path.sep)))];
  if (dirs.length && !out.length) return;
  console.error(dirs.length ? "qa-hand: 装好的 app 的数据目录不在这一轮的临时目录里：它自己另定了数据目录（读环境变量、搬旧目录），接着测点的就是这台机器上的真数据，关掉了、不测。" +
    `在 [blackbox.app] env 里把它指到 $APP_TMP 下面。它用的：${out.join("、")}；临时目录：${tmp}` :
    `qa-hand: 问不到装好的 app 的数据目录（${appProc.exitCode !== null || appProc.signalCode !== null ? "它首窗出来就退了" : "主进程不回话"}），核不了它的数据在不在这一轮的临时目录里：关掉了、不测`);
  await Promise.race([app.close().catch(() => {}), nap(5000)]);
  try { process.kill(-appProc.pid, "SIGKILL"); } catch { try { process.kill(appProc.pid, "SIGKILL"); } catch {} }
  process.exit(4);
}

// xvfb-run 管显示号、授权文件和收尾。驱动退出（包括被强杀）会关掉管道，保活的子进程读到 EOF 后退出。
let displayServer;
async function electronDisplay() {
  if (process.platform !== "linux") throw new Error("此平台的 Electron 需要原生桌面。请在隔离的测试桌面设置 QA_HEADLESS=0 再跑");
  displayServer = spawn("xvfb-run", ["-a", "-s", `-screen 0 ${W}x${H}x24 -nolisten tcp`, process.execPath, "-e",
    "console.log(JSON.stringify({ DISPLAY: process.env.DISPLAY, XAUTHORITY: process.env.XAUTHORITY })); process.stdin.resume()"],
    { stdio: ["pipe", "pipe", "inherit"], detached: true });
  const line = await new Promise((resolve, reject) => {
    displayServer.once("error", reject);
    displayServer.once("exit", (code) => reject(new Error(`xvfb-run 提前退出（${code}）`)));
    createInterface({ input: displayServer.stdout }).once("line", resolve);
  });
  return JSON.parse(line);
}

const electronTarget = process.env.QA_ELECTRON || process.env.QA_APP;
let display;
if (electronTarget && headless) {
  try {
    display = await electronDisplay();
  } catch (error) {
    console.error(`qa-hand: 启动隔离测试桌面失败（${error.message}）。` +
      (process.platform === "linux" ? "请安装 xvfb-run、Xvfb 和 xauth。" : "") + "本次未启动应用。");
    process.exit(2);
  }
}

// `--` 后面的值属于应用，不参与 Chromium 显示模式的选择。
function switchEnd(args) {
  const end = args.indexOf("--");
  return end < 0 ? args.length : end;
}

// 起（或重起）受测的 Electron：记 pid、给原生对话框打桩、等首窗、挂上跟窗
async function boot() {
  const env = { ...process.env, ...display };
  delete env.ELECTRON_RUN_AS_NODE; // 宿主留下的：带着它 Electron 会当成 node 跑
  delete env.ELECTRON_RENDERER_URL; // 开发服务器的地址：带着它会跳过打包好的界面
  if (env.APP_TMP) env.APP_TMP = fs.realpathSync(env.APP_TMP);
  const packed = process.env.QA_APP; // 装好的包：界面在包里，不带入口（带了它会当成要打开的文件）
  const where = packed ? {} : electronHome(process.env.QA_ELECTRON);
  const exe = packed || process.env.QA_ELECTRON_EXE || where.exe;
  const extra = JSON.parse(process.env.QA_ELECTRON_ARGS || "[]"); // 如 macOS 上的 --use-mock-keychain，免得钥匙串弹窗卡住
  if (display) {
    extra.splice(switchEnd(extra), 0, "--ozone-platform=x11", `--display=${display.DISPLAY}`);
    env.GDK_BACKEND = "x11";
    delete env.WAYLAND_DISPLAY;
    delete env.WAYLAND_SOCKET;
  }
  app = await withVideo(options => pw._electron.launch({ ...options, args: packed ? extra : [...extra, process.env.QA_ELECTRON], env, cwd: process.env.QA_ELECTRON_CWD || where.dir || process.cwd(),
    ...(exe ? { executablePath: exe } : {}) }));
  fs.mkdirSync(DIR, { recursive: true });
  appProc = app.process();
  fs.writeFileSync(path.join(DIR, "electron.pid"), String(appProc.pid)); // 先记 pid 再等首窗：首窗一直不来、驱动被收掉时，起它的人照这个 pid 杀
  await app.evaluate(STUB).catch(() => {});
  page = await app.firstWindow();
  if (packed) await sealed(); // 首窗出来时应用自己的起头代码都跑过了（定数据目录的那几句在最前面）
  winPages.clear();
  hidden.clear();
  homes.clear();
  homes.set(page, (home = page.url()));
  watch(page);
  const id = await winId(page, true); // 首窗：用 ready-to-show 推迟显示的也记上
  if (id) follow(page, id);
  const track = async (p) => {
    await p.waitForLoadState("domcontentloaded").catch(() => {});
    for (let i = 0; i < 20 && !p.isClosed(); i++) { // 照 once("ready-to-show", () => win.show()) 开的窗：最多等 3 秒显出来
      await nap(150);
      await settle(p);
      if (!hidden.has(p)) break;
    }
  };
  app.on("window", track);
  for (const p of app.windows()) if (p !== page) track(p); // 挂上监听之前就开了的窗（启动画面和主窗同一拍建出来的）：事件已经错过了，照样核一遍，不然手一直停在启动画面上
}

if (electronTarget) await boot();
else {
  const context = () => withVideo(options => browser.newContext({ ...options, viewport: { width: W, height: H } }));
  let target = process.env.QA_URL;
  if (process.env.QA_CDP) {
    browser = await pw.chromium.connectOverCDP(process.env.QA_CDP);
    if (headless) {
      const session = await browser.newBrowserCDPSession();
      const { product } = await session.send("Browser.getVersion");
      const command = await session.send("Browser.getBrowserCommandLine").catch(() => null);
      await session.detach();
      const args = command?.arguments ?? [];
      if (!product.startsWith("HeadlessChrome/") && !args.slice(1, switchEnd(args)).some((arg) => /^--headless(?:=|$)/.test(arg))) {
        console.error("qa-hand: CDP 需要专用无头 Chromium。请用 --headless --enable-automation 启动测试浏览器，本次未打开页面。");
        process.exit(2);
      }
    }
    if (!target) {
      const candidates = browser.contexts().flatMap((ctx) => ctx.pages()).map((p) => p.url()).filter((url) => /^(https?|file):/.test(url));
      if (candidates.length !== 1) {
        console.error("qa-hand: CDP 没有唯一的目标网页，请在 [blackbox] 写明 url。未操作已有页面");
        process.exit(2);
      }
      target = candidates[0];
    }
    // CDP 已有的页、登录态和新开的其他标签均不接管。不能建隔离上下文的连接不回退到共享窗口。
    cdpContext = await context().catch(() => {
      console.error("qa-hand: CDP 建不了独立测试上下文，未操作已有页面。请改用支持独立上下文的 Chromium");
      process.exit(2);
    });
  } else browser = await pw.chromium.launch({ headless });
  page = await (cdpContext ?? await context()).newPage();
  watch(page);
  await page.goto(target, { waitUntil: "domcontentloaded" });
  homes.set(page, (home = page.url()));
  page.context().on("page", (p) => {
    watch(p);
    page = p;
    p.waitForLoadState("domcontentloaded").then(() => homes.set(p, p.url())).catch(() => {});
  });
}

// 在页面里量：可点元素（编号写进 data-qa-hand；带名字和现在的状态）· 面板和表格列的位置 · 要横向滚才看得全的容器 · 看得见的文字。名字只取屏幕上看得见的字，不带 class、testid。
// 编号跟着元素走：元素活着编号就不变，新元素从驱动手里的计数器（next）取新号，号不复用、换了页面也不回头。会话一条命令里串着下两步时，
// 第二步拿的还是它看到的那棵树上的编号：指的要么还是那个元素，要么「编号不在」，不会落到别的元素头上。
const MEASURE = ({ next }) => {
  const vis = (el) => {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    // 透明的原生勾选框 / 单选框照列：组件库常把它透明地盖在自己画的框上，点得中、状态也在它身上（标了 aria-hidden、不收指针事件的是纯陪衬，不列）
    const ghost = el.tagName === "INPUT" && /^(checkbox|radio)$/.test(el.type) && el.getAttribute("aria-hidden") !== "true" && s.pointerEvents !== "none";
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none" && (+s.opacity > 0 || ghost);
  };
  const tidy = (s, n) => String(s ?? "").trim().replace(/\s+/g, " ").slice(0, n);
  const say = (el, n) => tidy(el.getAttribute("aria-label") || el.innerText || el.value || el.placeholder || el.title || "", n);
  // 表单控件叫什么：aria-label → aria-labelledby 指的字 → 关联的 <label> → 占位符 → title（填进去的值不算名字，另给）
  const field = (el) => /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) && !/^(button|submit|reset|image)$/.test(el.type);
  const named = (el, n) => {
    const by = (el.getAttribute("aria-labelledby") || "").split(/\s+/).map((i) => document.getElementById(i)?.innerText || "").join(" ");
    if (!field(el)) return tidy(el.getAttribute("aria-label") || by, n) || say(el, n);
    return tidy(el.getAttribute("aria-label") || by || [...(el.labels ?? [])].map((l) => l.innerText).join(" ") || el.placeholder || el.title || "", n);
  };
  // 控件现在是什么状态：填了什么（密码打码）· 勾没勾 · 选没选中 · 展没展开 · 置灰没有。不截图也看得出「这一步起没起作用」
  const state = (el) => {
    const out = {}, aria = (k) => el.getAttribute(`aria-${k}`);
    if (el.tagName === "SELECT") out.value = tidy(el.selectedOptions[0]?.innerText, 80);
    else if (el.type === "password") out.value = el.value ? `${"•".repeat(Math.min(el.value.length, 8))}（${el.value.length} 位）` : "";
    else if (el.type === "file") out.value = [...el.files].map((f) => f.name).join("、");
    else if (el.type === "checkbox" || el.type === "radio") out.checked = el.checked;
    else if (field(el)) out.value = tidy(el.value, 80);
    else if (el.isContentEditable || /^(textbox|searchbox|combobox|spinbutton)$/.test(el.getAttribute("role") || "")) out.value = tidy(el.innerText || aria("valuetext") || "", 80);
    if (aria("checked")) out.checked = aria("checked") === "mixed" ? "mixed" : aria("checked") === "true";
    if (aria("selected") === "true" || el.selected) out.selected = true;
    if (aria("expanded")) out.expanded = aria("expanded") === "true";
    else if (el.tagName === "SUMMARY") out.expanded = !!el.parentElement?.open;
    if (aria("pressed")) out.pressed = aria("pressed") === "true";
    if (el.matches(":disabled") || aria("disabled") === "true") out.disabled = true;
    return out;
  };
  const box = (el) => { const r = el.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; };
  const edit = (el) => /^(INPUT|TEXTAREA)$/.test(el.tagName) || el.isContentEditable || /^(textbox|searchbox|spinbutton)$/.test(el.getAttribute("role") || "");
  const loose = (el) => { // 文字溢出不作数：自己会横向滚，或在缩放 / 变换过的画布里（换算出来的亚像素差）
    if (/^(auto|scroll)$/.test(getComputedStyle(el).overflowX)) return true;
    for (let e = el; e; e = e.parentElement) if (getComputedStyle(e).transform !== "none") return true;
    return false;
  };
  // 文字本身超没超出装它的盒子：逐个文字节点量（Range 的矩形不受 overflow 裁剪影响）。绝对 / 固定定位的后代（挂在边上的折叠钮、角标）撑出来的不算；
  // 哪一层写了省略号都算有省略号；文字外面先碰到会横向滚的盒子，那段也不算。返回 {sw 文字到哪, cw 盒子多宽, ellipsis}
  const range = document.createRange();
  const fit = (el) => {
    let ellipsis = getComputedStyle(el).textOverflow === "ellipsis", over = 0, cw = el.clientWidth;
    const tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let t, n = 0; (t = tw.nextNode()) && n < 40; n++) {
      if (!t.nodeValue.trim()) continue;
      let box = el, skip = false;
      for (let p = t.parentElement; p && p !== el; p = p.parentElement) {
        const s = getComputedStyle(p);
        if (s.position === "absolute" || s.position === "fixed" || /^(auto|scroll)$/.test(s.overflowX)) { skip = true; break; }
        if (s.textOverflow === "ellipsis") ellipsis = true;
        if (box === el && s.overflowX !== "visible") box = p; // 最里面那个会裁的盒子
      }
      if (skip) continue;
      range.selectNodeContents(t);
      const r = range.getBoundingClientRect(), c = box.getBoundingClientRect();
      const out = Math.max(r.right - c.right, c.left - r.left);
      if (r.width && out > over) { over = out; cw = box.clientWidth; }
    }
    return { sw: Math.round(cw + over), cw, ellipsis };
  };
  const els = [], labels = [], used = new Set();
  const ctl = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[role=radio],[role=switch],[role=option],[role=combobox],[role=textbox],[contenteditable=true],[tabindex]:not([tabindex="-1"])';
  const top = [...document.querySelectorAll('[role=dialog],dialog[open],[aria-modal="true"]')].filter(vis).pop(); // 最上层的弹窗：它里面的控件先列
  for (const el of document.querySelectorAll("[data-qa-hand]")) next = Math.max(next, Number(el.getAttribute("data-qa-hand")) + 1 || 0); // 上一回量到一半超时、结果没回到驱动的：页上已经发出去的号不再发第二遍
  // 编号认的是「这个元素 + 它的名字 + 它所在的那一行」：列表删了一行、框架照下标原地重排时，元素还是那个、里面换了一条数据，这时发新号，
  // 会话照旧树串着下的第二步落空（编号不在），不会点到另一条数据头上
  const rowText = new Map(), sig = (el, name) => {
    const row = el.closest("li,tr,[role=row],[role=listitem],[role=option],[role=treeitem]");
    if (row && !rowText.has(row)) rowText.set(row, tidy(row.innerText, 80));
    let h = 2166136261;
    for (const ch of `${name}\n${row ? rowText.get(row) : ""}`) h = Math.imul(h ^ ch.codePointAt(0), 16777619);
    return String(h >>> 0);
  };
  const all = [...document.querySelectorAll(ctl)].filter(vis); // 置灰的照列，标出来
  for (const el of top ? [...all.filter((e) => top.contains(e)), ...all.filter((e) => !top.contains(e))] : all) { // 弹窗常挂在 <body> 末尾：先数它里面的，300 个的上限砍不到它
    if (els.length >= 300) break;
    let id = Number(el.getAttribute("data-qa-hand"));
    const name = named(el, 60), mark = sig(el, name);
    if (!id || used.has(id) || el.getAttribute("data-qa-sig") !== mark) { // 新元素；被整块克隆出来、带着别人编号的；名字或所在的行换了的：发新号
      el.setAttribute("data-qa-hand", (id = next++));
      el.setAttribute("data-qa-sig", mark);
    }
    used.add(id);
    els.push({ id, kind: "ctl", tag: el.tagName.toLowerCase(), role: el.getAttribute("role") || (el.tagName === "INPUT" ? el.type : ""), name, ...state(el),
      ...(top?.contains(el) ? { dlg: true } : {}), ...box(el), ...fit(el), ...(edit(el) ? { edit: true } : {}), ...(loose(el) ? { noclip: true } : {}) });
    for (const a of ["aria-label", "placeholder", "title"]) { // 控件上读得到的标签和占位符：查没翻译的键、残留语种时跟屏幕上的字一起看
      const v = (el.getAttribute(a) || "").trim();
      if (v && labels.length < 300) labels.push(v.slice(0, 120));
    }
  }
  // 默认窗口下要横向滚才看得全的容器（月历少一列、表格右边几列看不到）：内容比可见区宽。带上完全落在可见区外面的那几段字
  const wide = (el, name, sw, cw) => {
    const c = el === document.documentElement ? { left: 0, right: innerWidth } : el.getBoundingClientRect(), cut = [];
    const tw = document.createTreeWalker(el === document.documentElement ? document.body : el, NodeFilter.SHOW_TEXT);
    for (let t; (t = tw.nextNode()) && cut.length < 3;) {
      const s = t.nodeValue.trim().slice(0, 12);
      if (!s || cut.includes(s) || !vis(t.parentElement)) continue;
      range.selectNodeContents(t);
      const r = range.getBoundingClientRect();
      if (r.width && (r.left >= c.right - 1 || r.right <= c.left + 1)) cut.push(s);
    }
    els.push({ kind: "hscroll", tag: el.tagName.toLowerCase(), name, ...box(el), sw, cw, cut });
  };
  if (document.documentElement.scrollWidth - innerWidth >= 8) wide(document.documentElement, "整个页面", document.documentElement.scrollWidth, innerWidth);
  let found = 0, inner = 0; // inner：页面里各个盒子滚到哪的总和（面板里翻了页，窗口的滚动位置不变，靠它看得出）
  for (const el of document.body.querySelectorAll("*")) {
    inner += el.scrollTop + el.scrollLeft;
    if (found >= 8) continue;
    if (el.scrollWidth - el.clientWidth < 8 || el.clientWidth < 80 || /^(INPUT|TEXTAREA|PRE|CODE|SELECT)$/.test(el.tagName) || el.isContentEditable) continue;
    if (!/^(auto|scroll)$/.test(getComputedStyle(el).overflowX) || !vis(el)) continue;
    found++;
    wide(el, el.getAttribute("aria-label") || say(el, 24), el.scrollWidth, el.clientWidth);
  }
  for (const el of document.querySelectorAll("main,aside,nav,[role=main],[role=dialog],dialog[open],table,th,[role=columnheader]")) {
    if (vis(el)) els.push({ kind: /^th$|columnheader/i.test(el.tagName + (el.getAttribute("role") || "")) ? "col" : "panel", tag: el.tagName.toLowerCase(), name: say(el, 24), ...box(el) });
  }
  const texts = [], tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t; (t = tw.nextNode()) && texts.length < 400;) {
    const p = t.parentElement, s = t.nodeValue.trim();
    if (s && p && !/^(SCRIPT|STYLE|NOSCRIPT)$/.test(p.tagName) && vis(p)) texts.push(s.slice(0, 120));
  }
  const live = []; // 提示语、toast、弹窗里的字：不管这一步变没变都给
  for (const el of document.querySelectorAll('[role=alert],[role=status],[aria-live]:not([aria-live=off]),[role=dialog],dialog[open],[aria-modal="true"]')) {
    const t = vis(el) ? tidy(el.innerText, 200) : "";
    if (t && !live.includes(t) && live.length < 8) live.push(t);
  }
  const dlg = [...document.querySelectorAll("[role=dialog],dialog[open]")].filter(vis).pop();
  const url = location.protocol === "file:" ? "file:" + location.pathname.split("/").pop() + location.search + location.hash : location.href;
  return { url, title: document.title, dialog: dlg ? say(dlg, 200).split(/[\n。.]/)[0].slice(0, 40) || "弹窗" : "",
    vw: innerWidth, vh: innerHeight, sx: Math.round(scrollX), sy: Math.round(scrollY), ss: Math.round(inner), lang: document.documentElement.lang || "", els, texts, labels, live, next };
};

// 要点的元素点不点得中。中心没被压：null（照常点）；中心被压、有一个角空着：{at}（点那个角：格子里压着一条事项、钮上压着半截提示，都是正常设计）；
// 五个点全被压：有弹窗开着而它不在弹窗里 → {modal}（不是应用的毛病，先处理弹窗）；否则 {name, by}（真被挡住）。找不到返回 {gone}
// deny（↩ 只读格里手带来的词表）：名字里带这些词的控件看着会改数据，不点 → {denied}
const HIT = ({ id, deny }) => {
  const el = document.querySelector(`[data-qa-hand="${id}"]`);
  if (!el || !el.getClientRects().length || getComputedStyle(el).visibility === "hidden") return { gone: true }; // 不在了，或者现在不显示
  const title = (el.getAttribute("aria-label") || el.innerText || el.value || el.title || "").trim().replace(/\s+/g, " ").slice(0, 60);
  const esc = (w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); // 汉字的词按子串认；拉丁字母的词按整词认（Sender 不算 send）
  if ((deny ?? []).some((w) => new RegExp(/[\u4e00-\u9fff]/.test(w) ? esc(w) : `(?<![\\p{L}\\p{N}])${esc(w)}(?![\\p{L}\\p{N}])`, "iu").test(title))) return { denied: title };
  const say = (e) => (e.getAttribute("aria-label") || e.innerText || "").trim().replace(/\s+/g, " ").slice(0, 30);
  let over;
  // 够得着就别动（滚到正中会把页面滚走）。五个点全被压，再滚到正中试一次：贴着视口边停下的元素常被固定的顶栏 / 底栏压住，那不是被挡
  for (const block of ["nearest", "center"]) {
    el.scrollIntoView({ block, inline: "nearest" });
    const r = el.getBoundingClientRect(), dx = Math.min(4, r.width / 4), dy = Math.min(4, r.height / 4);
    over = undefined;
    for (const [x, y] of [[r.width / 2, r.height / 2], [dx, dy], [r.width - dx, dy], [dx, r.height - dy], [r.width - dx, r.height - dy]]) {
      const top = document.elementFromPoint(r.x + x, r.y + y);
      if (top && (el.contains(top) || top.contains(el))) return over === undefined ? null : { at: { x, y } };
      over ??= top;
    }
  }
  const shown = (e) => { const b = e.getBoundingClientRect(), s = getComputedStyle(e); return b.width > 0 && b.height > 0 && s.visibility !== "hidden" && s.display !== "none"; };
  const dlg = [...document.querySelectorAll('[role=dialog],dialog[open],[aria-modal="true"]')].filter(shown).pop();
  // 弹窗开着、要点的不在弹窗里：压着它的是弹窗自己、弹窗是模态的、或者压着它的是一整面的遮罩，才算「弹窗挡着背景」；角上一个不挡事的非模态弹窗不顶这个罪
  const veil = (e) => { const b = e?.getBoundingClientRect(); return !!b && b.width >= innerWidth * 0.9 && b.height >= innerHeight * 0.9; };
  const modal = dlg && !dlg.contains(el) && (dlg.contains(over) || dlg.getAttribute("aria-modal") === "true" || (dlg.tagName === "DIALOG" && dlg.matches(":modal")) || veil(over));
  if (modal) return { modal: say(dlg).split(/[\n。.]/)[0] || "弹窗" };
  return { name: title.slice(0, 30) || el.tagName.toLowerCase(), by: over ? say(over) || over.tagName.toLowerCase() : "视口外" }; // 没字的控件（输入框、图标钮）也照实回，不能点没点上还不吭声
};

// 动作之后等页面静下来再量，不然量到的常是旧树：DOM 有 QUIET_MS 没变动，而且这一步引出来的 xhr / fetch 都回来了（回来以后再等一轮 DOM）。封顶 CALM_MS。
// 以前只等 networkidle 加 150 毫秒：networkidle 是页面载入时的一次性状态，之后等于不等；渲染层不发请求的应用更是只等了 150 毫秒
const QUIET = ([quiet, cap]) => new Promise((done) => {
  const end = () => { mo.disconnect(); clearTimeout(soft); clearTimeout(hard); done(); };
  const mo = new MutationObserver(() => { clearTimeout(soft); soft = setTimeout(end, quiet); });
  let soft = setTimeout(end, quiet);
  const hard = setTimeout(end, cap);
  mo.observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
});
async function calm(p, since) {
  const end = Date.now() + CALM_MS, left = () => Math.max(50, end - Date.now());
  const waiting = () => [...(flying.get(p)?.values() ?? [])].some((t) => t >= since); // 这一步之后才发的请求；之前就挂着的长连接不等
  while (Date.now() < end && !p.isClosed() && !crashed.has(p)) {
    await p.waitForLoadState("domcontentloaded", { timeout: left() }).catch(() => {});
    if (!(await within(p.evaluate(QUIET, [QUIET_MS, left()]), left() + 1000).then(() => true, () => false))) { await nap(100); continue; } // 等到一半页面跳走了：重来（页面不回话的，到点就不等了）
    if (!waiting()) return;
    while (waiting() && Date.now() < end) await nap(50);
  }
}

let nextId = 1; // 下一个没用过的元素编号：所有窗口共用一个，只增不减
let origin = null; // ↩ 只读格进格时的原页：真地址只留在驱动里（发出去的 url 是脱敏的 file:<文件名>，拿它 goto 会找错地方）

// 收受测窗口。好好关（最多等 CLOSE_MS：应用关窗时可能弹一个同步的原生确认框，close() 就不回来了），还活着就照 pid 强杀，等它真退了再回。
// Playwright 起的 Electron 自成一个进程组：杀整组，渲染进程、GPU 进程一起走。驱动一死没人管它，所以一定在退出之前做完。
const CLOSE_MS = Number(process.env.QA_CLOSE_MS || 10000);
// [blackbox] reset_dirs：换人时要清掉的目录（登录态、用户数据）。只认本轮临时目录 $APP_TMP 下面的，别的一概不删
const RESET_DIRS = JSON.parse(process.env.QA_RESET_DIRS || "[]").map((d) => path.resolve(d))
  .filter((d) => process.env.APP_TMP && d.startsWith(path.resolve(process.env.APP_TMP) + path.sep));
async function closeApp() {
  const proc = app && appProc, gone = proc && new Promise((r) => (proc.exitCode !== null || proc.signalCode !== null ? r() : proc.once("exit", r)));
  await Promise.race([Promise.resolve().then(() => (app ?? cdpContext ?? browser)?.close()).catch(() => {}), new Promise((r) => setTimeout(r, CLOSE_MS))]);
  if (proc?.pid && proc.exitCode === null && proc.signalCode === null) {
    try { process.kill(-proc.pid, "SIGKILL"); } catch { try { process.kill(proc.pid, "SIGKILL"); } catch {} }
  }
  if (gone) await Promise.race([gone, new Promise((r) => setTimeout(r, 3000))]);
}

const GONE = (id) => `页上没有编号 ${id}（它不在了、现在不显示，或者它的名字 / 所在的那一行换了）：这个号以后也不会再用，先 look 看现在的树`;
const deadSnap = (p) => ({ url: mask(p.url()), title: "", dialog: "", vw: W, vh: H, lang: "", els: [], texts: [], labels: [], live: [], dead: true });
const alive = async (p) => !crashed.has(p) && (await within(p.evaluate(() => 1), 1500).then(() => true, () => false)); // 这张页还回不回话
// 应用没了（Electron）：进程退了——会话点了「退出」、主进程崩了——或者窗口一个不剩。原来的窗口上什么都做不了，回一份空快照说清楚是哪一种；
// 不是好好退的（退出码不是 0、被信号杀的）才算应用的错，记一条 crash。要接着测只有换人（reset）那条路：它会把应用重起。
let goneTold = false; // 这回「没了」报过错没有（重起以后清掉）
async function goneSnap() {
  const proc = appProc;
  if (proc.exitCode === null && proc.signalCode === null) await Promise.race([new Promise((r) => proc.once("exit", r)), nap(1500)]); // 窗口先关、进程后退：等一下看它到底退没退
  const code = proc.exitCode, sig = proc.signalCode, quiet = code === 0 || (code === null && sig === null);
  const note = code === null && sig === null ? "应用的窗口都关了（进程还在）" : code === 0 ? "应用退出了" : `应用的主进程没了（${sig ? "信号 " + sig : "退出码 " + code}）`;
  if (!quiet && !goneTold) errors.push({ type: "crash", msg: note });
  goneTold = true;
  return { ...deadSnap(page), gone: note, console: consoles.splice(0), native: natives.splice(0), blocked: null, errors: errors.splice(0) };
}
// 关应用、清掉点名的目录、重起、重新跟上主窗口。换人时用（登录态放在主进程 / 用户目录里的应用，清 cookie 清不掉）；窗口崩了、卡死了、应用退了、拦着不让回入口时也只有这一条路
async function restart() {
  goneTold = false;
  await closeApp();
  for (const d of RESET_DIRS) {
    fs.rmSync(d, { recursive: true, force: true });
    fs.mkdirSync(d, { recursive: true });
  }
  await boot();
  for (const first = page, end = Date.now() + 2500; page === first && Date.now() < end;) await nap(150); // 首窗是启动画面的：等主窗换上来再量（没有启动画面的白等 2.5 秒）
  origin = null;
}

async function act(c) {
  const sel = `[data-qa-hand="${c.id}"]`;
  for (const p of [...hidden]) await settle(p);
  if (page.isClosed()) page = pages().at(-1) ?? page;
  if (app && c.op !== "reset" && (page.isClosed() || appProc.exitCode !== null || appProc.signalCode !== null)) { // 应用没了：别往下走（下面每一句都要窗口，会一路抛到 500，手就以为驱动死了）
    if (c.op === "shot") return;
    const snap = await goneSnap();
    return ["look", "save-origin"].includes(c.op) ? snap : { ...snap, op_error: `${c.op}：${snap.gone}，这一步没做（要接着测先 switch-user：它会把应用重起）` };
  }
  if (app && c.op === "look") await page.waitForLoadState("domcontentloaded", { timeout: STEP_MS }).catch(() => {});
  const vp = page.viewportSize();
  if (!app && vp && (vp.width !== W || vp.height !== H)) await within(page.setViewportSize({ width: W, height: H }), STEP_MS).catch(() => {}); // 视口锁死
  if (app) await app.browserWindow(page).then((w) => w.evaluate((w, s) => { // Electron：手在哪个窗口就锁哪个（启动画面换成主窗口后也锁得住）
    const [a, b] = w.getContentSize();
    if (a !== s.W || b !== s.H) { w.setResizable(true); w.setContentSize(s.W, s.H); }
  }, { W, H })).catch(() => {}); // 窗口正好在这时候没了：不在这抛，下面照常走到「量不了」那条路
  let blocked = null, opError = "", restarted = false;
  const began = Date.now();
  if (c.unbook) { // 进了新的一格：上一格预约了没用上的回答作废，别落到这一格的对话框头上
    jsAnswers.length = 0;
    if (app) await app.evaluate(() => { globalThis.__qaAnswers = { open: [], message: [] }; }).catch(() => {});
  }
  if (c.op === "shot") return void (await within(page.screenshot({ path: c.path, timeout: STEP_MS }), hung.has(page) ? 2000 : STEP_MS + 1000).catch(() => {})); // 崩了 / 卡死的页截不到图：照实没有，别把手卡在这
  if (hung.has(page) && c.op !== "reset") { // 上一回量的时候它就不回话了：先探一下缓过来没有；没有就马上照实回，别每条命令都等到超时
    if (await alive(page)) hung.delete(page);
    else return { ...deadSnap(page), console: consoles.splice(0), native: [], blocked: null, errors: errors.splice(0),
      ...(["look", "save-origin"].includes(c.op) ? {} : { op_error: `${c.op}：页面卡死了，不回话（这格照实盖 fail / blocked；要接着测先 switch-user）` }) };
  }
  try {
    if (["click", "dblclick", "rclick", "hover"].includes(c.op)) {
      blocked = await within(page.evaluate(HIT, { id: c.id, deny: c.deny }), STEP_MS);
      if (blocked?.gone) throw new Error(GONE(c.id));
      if (blocked?.denied) throw new Error(`↩ 只读对账格里不许点「${blocked.denied}」（看着会改数据）：这一格只去核、只点开看；要改数据的拆在别的格里做`);
      if (blocked?.modal) throw new Error(`有弹窗开着（「${blocked.modal}」），背景上的点不到：先处理弹窗（看树里弹窗上的钮）`);
      const at = { timeout: STEP_MS, ...(blocked?.at ? { position: blocked.at } : {}) };
      if (blocked && !blocked.at) void 0; // 真被挡住：不动手，照实回
      else if (c.op === "hover") await page.locator(sel).hover(at);
      else if (c.op === "rclick") await page.locator(sel).click({ ...at, button: "right" });
      else await page.locator(sel)[c.op](at);
    } else if (c.op === "drag") { // 从元素中心按住，拖一段位移（或拖到另一个元素的中心），松开。中间走十几小步：只认指针移动的分隔条、要 dragover 的拖放都得有
      const reach = async (id) => { // 不在了马上说（不等到超时）；在视口外面的先滚进来，鼠标只按得到看得见的地方
        const it = page.locator(`[data-qa-hand="${id}"]`);
        if (!(await within(it.count(), STEP_MS))) throw new Error(GONE(id));
        await it.scrollIntoViewIfNeeded({ timeout: STEP_MS });
        return it;
      };
      const mid = async (it, id) => {
        const b = await it.boundingBox({ timeout: STEP_MS }).catch(() => null);
        if (!b) throw new Error(GONE(id));
        return { x: b.x + b.width / 2, y: b.y + b.height / 2 };
      };
      const goal = c.to ? await reach(c.to) : null, grip = await reach(c.id); // 要按住的那个最后滚：它一定得在视口里
      const from = await mid(grip, c.id), to = goal ? await mid(goal, c.to) : { x: from.x + Number(c.dx || 0), y: from.y + Number(c.dy || 0) };
      await page.mouse.move(from.x, from.y);
      await page.mouse.down();
      await page.mouse.move(to.x, to.y, { steps: 12 });
      await page.mouse.up();
    } else if (c.op === "type") {
      if (!(await within(page.locator(sel).count(), STEP_MS))) throw new Error(GONE(c.id));
      if (c.secret !== undefined) { // 填口令：别名换成口令，只许填进口令框（填进看得见的框，口令就露在屏幕和截图上了）
        const word = SECRETS.get(String(c.secret));
        if (!word) throw new Error(`没有「${c.secret}」的口令（给了口令的账号：${[...SECRETS.keys()].join("、") || "没有"}）`);
        if (!(await within(page.locator(sel).evaluate((el) => el.tagName === "INPUT" && el.type === "password"), STEP_MS))) throw new Error(`[${c.id}] 不是口令框：口令只许填进口令框`);
        await page.locator(sel).fill(word, { timeout: STEP_MS });
      }
      else if (await within(page.locator(sel).evaluate((el) => el.tagName === "SELECT"), STEP_MS)) await page.locator(sel).selectOption({ label: c.text ?? "" }, { timeout: STEP_MS }); // 原生下拉框：选字面是它的那一项
      else await page.locator(sel).fill(c.text ?? "", { timeout: STEP_MS });
    }
    else if (c.op === "press") await page.keyboard.press(c.key);
    else if (c.op === "upload") {
      if (c.id && !(await within(page.locator(sel).count(), STEP_MS))) throw new Error(GONE(c.id));
      if (app && !c.id && !(await within(page.locator("input[type=file]").count(), STEP_MS))) { // 页上没有文件框：文件入口是主进程的「选择文件」对话框，预约它下一次选这个
        await app.evaluate((_, f) => void globalThis.__qaAnswers.open.push([f]), c.file);
        return { armed: { kind: "open", file: path.basename(c.file) } }; // 只是预约：不量页面，攒着的报错、弹过的对话框留给下一步（手不看这一份应答，在这交出去就丢了）
      }
      await page.locator(c.id ? sel : "input[type=file]").first().setInputFiles(c.file, { timeout: STEP_MS });
    }
    else if (c.op === "answer") { // 预约下一个确认框按哪个钮（按钮上的字，或第几个）：主进程的原生确认框认；网页的 confirm 在浏览器里认，在 Electron 里也是转到主进程那一路
      if (app) await app.evaluate((_, t) => void globalThis.__qaAnswers.message.push(t), String(c.text ?? ""));
      else jsAnswers.push(String(c.text ?? ""));
      return { armed: { kind: "message", text: String(c.text ?? "") } }; // 同上：只是预约，不量页面
    }
    else if (c.op === "goto") {
      // 自测用它触发渲染崩溃。这一步只导航，报警留给下一次 qa-hand look 读取、落盘。
      return page.goto(c.url, { waitUntil: "domcontentloaded", timeout: STEP_MS }).then(() => ({}), (e) => ({ op_error: e.message }));
    }
    else if (c.op === "save-origin") origin = { page, url: page.url() };
    else if (c.op === "back-origin" && origin) {
      if (!origin.page.isClosed()) page = origin.page;
      await page.goto(origin.url, { waitUntil: "domcontentloaded", timeout: STEP_MS });
      origin = null;
    }
    else if (c.op === "reset") {
      const stuck = !(await alive(page)); // 崩了或卡死的页救不回来
      if (app && (RESET_DIRS.length || stuck)) { // Electron：配了 reset_dirs 的换人就是重起；没配的，窗口崩了 / 卡死了也只能重起（这时用户数据不清）
        await restart();
        restarted = true;
      } else {
        if (stuck) { // 浏览器：同一个浏览器里另开一张（下面照常清存储、回入口），旧的关掉
          const old = page;
          page = await old.context().newPage();
          homes.set(page, homes.get(old) ?? home);
          old.close().catch(() => {});
        }
        await page.context().clearCookies();
        await within(page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); }), 3000).catch(() => {}); // 页面量不了时清不了：照样回入口
        if (page.isClosed()) page = pages().at(-1) ?? page;
        try {
          await page.goto(homes.get(page) ?? home, { waitUntil: "domcontentloaded", timeout: STEP_MS });
        } catch (e) { // Electron 里原地回不到入口（页面拦着不让走）：重起
          if (!app) throw e;
          await restart();
          restarted = true;
        }
      }
    }
    if (!["look", "save-origin"].includes(c.op)) await calm(page, began); // 晚一拍的重绘、异步抛的错、这一步引出来的请求：等它们落到这一步头上
  } catch (e) { // 手自己的操作没成（点了不存在的编号、对按钮 type、超时）：不是应用的错，单独回给 qa-hand，不进 errors
    opError = `${c.op}${/Timeout/.test(e.message) ? " 超时" : ""}：${String(e.message).split("\n")[0]}`;
  }
  // 量一遍。窗口还在但量不了：导航中途的等一下再量一次；还不行就是渲染进程崩了 / 页面卡死（MEASURE_MS 没应），
  // 回一份空快照带一条报错。别回 500：手会以为驱动没了，把会话叫停，崩溃反而进不了报警
  const measure = (p) => within(p.evaluate(MEASURE, { next: nextId }), MEASURE_MS).then(({ next, ...s }) => { nextId = Math.max(nextId, next ?? nextId); return s; });
  const dead = (e) => {
    const why = String(e.message || e).split("\n")[0].trim(), er = /crash/i.test(why) ? { type: "crash", msg: "渲染进程崩了" } : { type: "hang", msg: `页面量不了（${why}）` };
    (er.type === "crash" ? crashed : hung).add(page);
    if (!errors.some((x) => x.type === er.type && x.msg === er.msg)) errors.push(er);
    return deadSnap(page);
  };
  const cur = page;
  const snap = await measure(cur).catch(async (e) => {
    if (/秒没应$/.test(String(e.message))) return dead(e); // 到点没应就是卡死了：不再等一遍
    await nap(300);
    if (cur.isClosed() && page.isClosed()) page = pages().at(-1) ?? page; // 这一步把当前窗关了：量退回去的那个
    if (page.isClosed() && app) return goneSnap(); // 一个窗口都不剩（这一步让应用退了、或者把最后一个窗关了）：照实回，不抛
    return page.isClosed() ? Promise.reject(e) : measure(page).catch(dead);
  });
  if (snap.gone) return { ...snap, ...(opError ? { op_error: opError } : {}) };
  if (app) natives.push(...((await app.evaluate(() => globalThis.__qaDialogs?.splice(0) ?? []).catch(() => [])) ?? [])); // 主进程这一步里弹过的原生对话框
  return { ...snap, ...(I18N ? { i18n: i18nOf(snap, c.lang) } : {}), console: consoles.splice(0), native: natives.splice(0), ...(restarted ? { restarted, wiped: RESET_DIRS.length > 0 } : {}),
    blocked: blocked && "by" in blocked ? blocked : null, errors: errors.splice(0), ...(opError ? { op_error: opError } : {}) };
}

let shutting;
async function shutDown() {
  try {
    if (record && !app && !cdpContext) await within(page.context().close(), 2000).catch(noVideo);
    await closeApp();
  } finally {
    if (displayServer && displayServer.exitCode === null && displayServer.signalCode === null) {
      const closed = new Promise((resolve) => displayServer.once("close", resolve));
      displayServer.stdin.end();
      await within(closed, CLOSE_MS).catch(() => {
        try { process.kill(-displayServer.pid, "SIGKILL"); } catch {}
      });
    }
  }
}
const shut = () => (shutting ??= shutDown());
for (const sig of ["SIGTERM", "SIGHUP", "SIGINT"]) process.on(sig, () => shut().finally(() => process.exit(0)));

let queue = Promise.resolve();
const server = http.createServer((req, res) => {
  let body = "";
  req.on("data", (d) => (body += d));
  req.on("end", () => {
    queue = queue.then(async () => {
      const c = JSON.parse(body || "{}");
      if (c.op === "quit") { // 先把窗口收干净再应答：起它的人一收到应答就会把驱动整组杀掉
        await shut();
        return res.end("{}", () => process.exit(0));
      }
      res.setHeader("Content-Type", "application/json");
      const refused = !OPS.has(c.op) ? "不认的 op" : c.op === "shot" && !(path.dirname(path.resolve(String(c.path ?? ""))) === SHOTS && String(c.path).endsWith(".png")) ? "截图只许存在截图目录里" : "";
      const row = { t: new Date().toISOString(), op: String(c.op), tok: c.tok ?? null, ...timestamp(c), ...(c.id ? { id: c.id } : {}), ...(refused ? { refused } : {}) };
      try { fs.appendFileSync(path.join(DIR, "driver-ops.jsonl"), JSON.stringify(row) + "\n"); } catch {}
      console.log(`${row.t} ${row.op}${row.id ? " " + row.id : ""}${refused ? " ✗ " + refused : ""}`);
      if (refused) return res.end(JSON.stringify({ op_error: `${c.op}：${refused}` }));
      res.end(JSON.stringify(veil((await act(c)) ?? {})));
    }).catch((e) => { res.statusCode = 500; res.end(JSON.stringify({ errors: [{ type: "driver", msg: String(e.message || e) }] })); });
  });
});
server.listen(0, "127.0.0.1", () => {
  fs.mkdirSync(DIR, { recursive: true });
  fs.writeFileSync(path.join(DIR, "port"), String(server.address().port));
});
