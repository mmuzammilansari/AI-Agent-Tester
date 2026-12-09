import { NextRequest, NextResponse } from "next/server";

const BACKEND_URL = (
  process.env.BACKEND_URL || "http://127.0.0.1:8000"
).replace(/\/$/, "");

const APP_API_KEY = process.env.APP_API_KEY || "";

const FORWARD_HEADERS = ["authorization", "content-type", "accept"];

type RouteParams = { params: Promise<{ path: string[] }> };

async function proxy(req: NextRequest, ctx: RouteParams): Promise<NextResponse> {
  const segments = (await ctx.params).path;
  if (
    segments.length === 0 ||
    segments.some((s) => s === "" || s === ".." || s === ".")
  ) {
    return NextResponse.json({ detail: "Bad path" }, { status: 400 });
  }

  const target = `${BACKEND_URL}/${segments.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;

  const headers: Record<string, string> = {};
  for (const name of FORWARD_HEADERS) {
    const v = req.headers.get(name);
    if (v) headers[name] = v;
  }
  if (APP_API_KEY) headers["x-api-key"] = APP_API_KEY;

  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: req.method,
      headers,
      body: req.body,
      redirect: "error",
      // @ts-expect-error duplex required for streaming body in Node
      duplex: "half",
    });
  } catch {
    return NextResponse.json(
      { detail: "Backend unreachable" },
      { status: 502 },
    );
  }

  const resHeaders: Record<string, string> = {};
  const ct = upstream.headers.get("content-type");
  if (ct) resHeaders["content-type"] = ct;
  const cd = upstream.headers.get("content-disposition");
  if (cd) resHeaders["content-disposition"] = cd;

  return new NextResponse(upstream.body, {
    status: upstream.status,
    headers: resHeaders,
  });
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const DELETE = proxy;
