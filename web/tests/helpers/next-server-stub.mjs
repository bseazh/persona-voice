// 行为测试桩：模拟 next/server 的 transport 层（Next 15 不导出 next/server 运行时入口）。
// 只提供路由处理器用到的 NextRequest（cookie/json/nextUrl）与 NextResponse.json。
export class NextRequest {
  #method;
  #headers;
  #body;
  #url;
  constructor(url, init = {}) {
    this.#url = url;
    this.#method = init.method || "GET";
    this.#headers = new Headers(init.headers || {});
    this.#body = init.body ?? null;
    this.nextUrl = { searchParams: new URL(url).searchParams };
  }
  get headers() {
    return this.#headers;
  }
  get cookies() {
    const raw = this.#headers.get("cookie") || "";
    const map = new Map(
      raw
        .split(";")
        .map((s) => s.trim())
        .filter(Boolean)
        .map((kv) => {
          const i = kv.indexOf("=");
          return [kv.slice(0, i), decodeURIComponent(kv.slice(i + 1))];
        }),
    );
    return { get: (name) => (map.has(name) ? { value: map.get(name) } : undefined) };
  }
  async json() {
    if (this.#body == null) return {};
    return JSON.parse(this.#body);
  }
}

export class NextResponse extends Response {
  static json(data, init) {
    return new Response(JSON.stringify(data), {
      status: init?.status || 200,
      headers: { "content-type": "application/json", ...(init?.headers || {}) },
    });
  }
}
