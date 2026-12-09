// 行为测试模块钩子：把路由源码里的 "@/..." 别名解析到真实文件或测试桩，
// 使 Next.js 路由处理器可以在 node --test 下按真实行为调用（阶段 6.7）。
import { accessSync, constants } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

export const WEB_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");

const STUB_MAP = {
  "next/server": pathToFileURL(path.join(WEB_ROOT, "tests/helpers/next-server-stub.mjs")).href,
  "@/lib/consultation": pathToFileURL(path.join(WEB_ROOT, "tests/helpers/consultation-stub.mjs")).href,
  "@/lib/phone": pathToFileURL(path.join(WEB_ROOT, "tests/helpers/phone-stub.mjs")).href,
};

const EXT_CANDIDATES = [".ts", ".tsx", ".mts", "/index.ts"];

function probeAlias(alias) {
  const rel = alias.slice(2); // "@/lib/x" -> "lib/x"
  const base = path.join(WEB_ROOT, rel);
  for (const ext of EXT_CANDIDATES) {
    try {
      accessSync(base + ext, constants.R_OK);
      return pathToFileURL(base + ext).href;
    } catch {
      // try next candidate
    }
  }
  return null;
}

export async function resolve(specifier, context, nextResolve) {
  if (specifier.startsWith("@/") || specifier === "next/server") {
    const mapped = STUB_MAP[specifier] ?? probeAlias(specifier);
    if (mapped) return { url: mapped, shortCircuit: true };
  }
  return nextResolve(specifier, context);
}
