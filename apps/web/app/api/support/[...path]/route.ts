import { NextRequest, NextResponse } from 'next/server';
import { backendFetch } from '@/lib/api/server';

type RouteContext = { params: Promise<{ path: string[] }> };

const SOLANA_CONFIRMATION_TIMEOUT_MS = 45_000;

async function forward(request: NextRequest, context: RouteContext) {
  const { path } = await context.params;
  const suffix = path.join('/');
  if (!suffix || suffix.includes('..')) {
    return NextResponse.json({ detail: 'Public support route not found' }, { status: 404 });
  }
  const backendPath = `/api/v1/support/public/${suffix}${request.nextUrl.search}`;
  const headers = new Headers({ Accept: 'application/json' });
  const contentType = request.headers.get('content-type');
  if (contentType) headers.set('Content-Type', contentType);
  const confirmsSolanaTransfer = request.method === 'POST'
    && suffix.endsWith('/confirm')
    && suffix.includes('/solana-intents/');
  const response = await backendFetch(backendPath, {
    method: request.method,
    headers,
    body: request.method === 'POST' ? await request.arrayBuffer() : undefined,
    signal: confirmsSolanaTransfer
      ? AbortSignal.timeout(SOLANA_CONFIRMATION_TIMEOUT_MS)
      : undefined,
  });
  return new NextResponse(response.body, {
    status: response.status,
    headers: {
      'Content-Type': response.headers.get('content-type') ?? 'application/json',
      'Cache-Control': 'no-store',
    },
  });
}

export const GET = forward;
export const POST = forward;
