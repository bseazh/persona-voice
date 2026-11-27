// 工作站租赁询价：把各通电话的回传整理成可比价表（CSV，Excel 可直接打开）和对比表（Markdown，打印到屏幕）。
// 输入是工作台的「会话详情」JSON：selftest-ui-rental.cjs 落盘的 session-*.json，或者用 --base/--id 现取。
//
//   node scripts/rental-compare.cjs a.json b.json [-o 比价表.csv]
//   node scripts/rental-compare.cjs --base http://127.0.0.1:5050 --id <会话编号> [<会话编号>…] [-o 比价表.csv]
//
// 现取时密码读环境变量 CONSULT_PW，来源校验用的地址读 CONSULT_ORIGIN（不填取 --base）。
// 生产库的会话只能在服务器上走回环地址取（Mac 本地有代理 TLS 劫持，打不了正式域名）。
// 计算规则见 web/lib/rental-compare.ts；这里只负责读文件、调接口、写文件。
const fs = require("node:fs");
const path = require("node:path");
const root = path.resolve(__dirname, "..");
const ts = require(path.join(root, "web", "node_modules", "typescript"));

function loadCompare() {
  const code = ts.transpileModule(fs.readFileSync(path.join(root, "web", "lib", "rental-compare.ts"), "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS },
  }).outputText;
  const ctx = { exports: {} };
  new Function("module", "exports", code)(ctx, ctx.exports);
  return ctx.exports;
}

function parseArgs(argv) {
  const out = { files: [], ids: [], base: "", origin: "", csv: "" };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "-o") out.csv = argv[++i];
    else if (a === "--base") out.base = argv[++i].replace(/\/$/, "");
    else if (a === "--origin") out.origin = argv[++i];
    else if (a === "--id") while (argv[i + 1] && !argv[i + 1].startsWith("-")) out.ids.push(argv[++i]);
    else out.files.push(a);
  }
  return out;
}

async function fetchSessions({ base, origin, ids }) {
  const headers = { "Content-Type": "application/json", "x-consultation": "1", Origin: origin || base };
  const login = await fetch(base + "/api/consult/login", { method: "POST", headers, body: JSON.stringify({ password: process.env.CONSULT_PW || "" }) });
  if (!login.ok) throw Error("登录失败 " + login.status + "：" + (await login.text()).slice(0, 120));
  const cookie = (login.headers.getSetCookie?.() || []).map((c) => c.split(";")[0]).join("; ");
  const sessions = [];
  for (const id of ids) {
    const r = await fetch(base + "/api/consult/session?id=" + id, { headers: { ...headers, Cookie: cookie } });
    if (!r.ok) throw Error("读取会话 " + id + " 失败 " + r.status);
    sessions.push(await r.json());
  }
  return sessions;
}

(async () => {
  const args = parseArgs(process.argv.slice(2));
  if (!args.files.length && !(args.base && args.ids.length)) {
    console.error("用法：rental-compare.cjs <会话json>… [-o 输出.csv]  或  --base <地址> --id <会话编号>… [-o 输出.csv]");
    process.exit(2);
  }
  const compare = loadCompare();
  const fromFiles = args.files.map((f) => JSON.parse(fs.readFileSync(f, "utf8")));
  const fromApi = args.base && args.ids.length ? await fetchSessions(args) : [];
  const sessions = [...fromFiles, ...fromApi].map((s) => (s.session && s.id ? s.session : s));
  const lines = compare.compareQuotes(sessions);

  const csv = "\uFEFF" + compare.toCsv(lines);
  const out = args.csv || path.join(root, "BigApple输出", "询价工作台-自测", "rental", "比价表-" + new Date().toISOString().slice(0, 10) + ".csv");
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(out, csv);
  console.log(compare.toMarkdown(lines));
  console.log("共 " + sessions.length + " 通电话，" + lines.length + " 行；CSV 已写入 " + path.relative(process.cwd(), out));
  const pending = lines.filter((l) => l.monthlyRent && !l.eligible);
  if (pending.length) console.log("有 " + pending.length + " 行因为缺项不能参与比较（见 CSV 的「不可比原因」列）。");
})().catch((e) => {
  console.error(String(e && e.message ? e.message : e));
  process.exit(1);
});
