// Forward same-origin API requests to the backend configured at runtime.
// Streaming response bodies are passed through for chat and order events.
export const runtime = "nodejs";
export const dynamic = "force-dynamic";

type Context = { params: Promise<{ path: string[] }> };

async function proxy(request: Request, context: Context): Promise<Response> {
  const { path } = await context.params;
  if (!path.length || path.some(segment => !segment || segment === "." || segment === ".." || /[\\/]/.test(segment))) {
    return Response.json({ detail: "Invalid API path" }, { status: 400 });
  }
  try {
    const origin = new URL(process.env.BACKEND_URL || "http://127.0.0.1:8000");
    if (!["http:", "https:"].includes(origin.protocol) || origin.username || origin.password ||
        origin.pathname !== "/" || origin.search || origin.hash) throw new Error("Invalid backend origin");
    const target = new URL("/api/" + path.map(encodeURIComponent).join("/"), origin);
    target.search = new URL(request.url).search;
    const headers = new Headers();
    for (const name of ["authorization", "content-type", "accept"]) {
      const value = request.headers.get(name);
      if (value) headers.set(name, value);
    }
    const hasBody = !["GET", "HEAD"].includes(request.method) && request.body !== null;
    const options: RequestInit & { duplex?: "half" } = {
      method: request.method, headers, cache: "no-store", redirect: "manual", signal: request.signal,
    };
    if (hasBody) { options.body = request.body; options.duplex = "half"; }
    const upstream = await fetch(target, options);
    const responseHeaders = new Headers();
    for (const name of ["content-type", "cache-control", "x-accel-buffering", "retry-after", "www-authenticate"]) {
      const value = upstream.headers.get(name);
      if (value) responseHeaders.set(name, value);
    }
    responseHeaders.set("cache-control", "no-store");
    const noBody = request.method === "HEAD" || [204, 205, 304].includes(upstream.status);
    return new Response(noBody ? null : upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch {
    return Response.json({ detail: "Backend unavailable" }, { status: 502 });
  }
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE, proxy as HEAD };
