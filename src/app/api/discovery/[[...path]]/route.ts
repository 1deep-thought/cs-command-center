import { forward, type ProxyContext } from "@/lib/proxy";

// Browser -> Discovery API (Delphina staff). Forwards only to /api/py/discovery; see src/lib/proxy.ts.
const PREFIX = "/api/py/discovery";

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
