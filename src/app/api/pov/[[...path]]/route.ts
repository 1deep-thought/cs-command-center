import { forward, type ProxyContext } from "@/lib/proxy";

// Browser -> PoV API (Delphina staff). Forwards only to /api/py/pov; see src/lib/proxy.ts.
const PREFIX = "/api/py/pov";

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
