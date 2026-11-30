import { forward, type ProxyContext } from "@/lib/proxy";

// Browser -> guest API: the only Python routes a prospect (an invited customer-side user) can
// use. Forwards only to /api/py/guest; see src/lib/proxy.ts.
const PREFIX = "/api/py/guest";

export async function GET(request: Request, context: ProxyContext) {
  return forward(request, context, PREFIX);
}
export async function POST(request: Request, context: ProxyContext) {
  return forward(request, context, PREFIX);
}
export async function PATCH(request: Request, context: ProxyContext) {
  return forward(request, context, PREFIX);
}
export async function DELETE(request: Request, context: ProxyContext) {
  return forward(request, context, PREFIX);
}
