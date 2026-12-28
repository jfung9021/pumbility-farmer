import { NextRequest, NextResponse } from "next/server";

import {
  LocalAnalysisNotFoundError,
  LocalAnalysisValidationError,
  localAnalysisEnabled,
  readLocalAnalysisPayload,
} from "../../../lib/local-analysis";
import { PHOENIX2 } from "../../../lib/mixes";


export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET(request: NextRequest) {
  const requestedMix = request.nextUrl.searchParams.getAll("mix");
  if (requestedMix.some(mix => mix !== PHOENIX2.key)) {
    return NextResponse.json(
      { error: "Unsupported mix. Expected phoenix2." },
      { status: 400, headers: { "Cache-Control": "no-store" } },
    );
  }
  const isLocalAnalysis = localAnalysisEnabled();
  if (!isLocalAnalysis) {
    return NextResponse.json(
      { error: "Local analysis mode is disabled." },
      { status: 404, headers: { "Cache-Control": "no-store" } },
    );
  }
  try {
    const payload = await readLocalAnalysisPayload();
    return NextResponse.json(payload, {
      headers: { "Cache-Control": "no-store, max-age=0" },
    });
  } catch (error) {
    if (error instanceof LocalAnalysisNotFoundError) {
      return NextResponse.json(
        { error: `No local analysis has been generated yet. Run npm run analyze:phoenix2.` },
        { status: 404, headers: { "Cache-Control": "no-store" } },
      );
    }
    if (error instanceof LocalAnalysisValidationError) {
      return NextResponse.json(
        { error: error.message },
        { status: 422, headers: { "Cache-Control": "no-store" } },
      );
    }
    return NextResponse.json(
      { error: "The local analysis could not be read." },
      { status: 500, headers: { "Cache-Control": "no-store" } },
    );
  }
}
