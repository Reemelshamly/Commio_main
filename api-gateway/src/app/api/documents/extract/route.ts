import { NextResponse } from 'next/server';
import mammoth from 'mammoth';
import pdfParse from 'pdf-parse/lib/pdf-parse.js';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const MAX_DOCUMENT_SIZE = 10 * 1024 * 1024;
const MAX_EXTRACTED_TEXT = 40_000;

function supportedDocument(file: File) {
  return /\.(pdf|docx|txt|md)$/i.test(file.name);
}

export async function POST(request: Request) {
  try {
    const formData = await request.formData();
    const file = formData.get('file');

    if (!(file instanceof File)) {
      return NextResponse.json(
        { success: false, error: 'A document is required.' },
        { status: 400 }
      );
    }
    if (!supportedDocument(file)) {
      return NextResponse.json(
        { success: false, error: 'Only PDF, DOCX, TXT, and Markdown files are supported.' },
        { status: 400 }
      );
    }
    if (file.size === 0 || file.size > MAX_DOCUMENT_SIZE) {
      return NextResponse.json(
        { success: false, error: 'Documents must be between 1 byte and 10 MB.' },
        { status: 400 }
      );
    }

    const buffer = Buffer.from(await file.arrayBuffer());
    let text: string;

    if (/\.pdf$/i.test(file.name)) {
      text = (await pdfParse(buffer)).text;
    } else if (/\.docx$/i.test(file.name)) {
      text = (await mammoth.extractRawText({ buffer })).value;
    } else {
      text = buffer.toString('utf8');
    }

    const normalizedText = text.replace(/\s+/g, ' ').trim();
    if (!normalizedText) {
      return NextResponse.json(
        { success: false, error: 'No readable text was found in this document.' },
        { status: 422 }
      );
    }

    return NextResponse.json({
      success: true,
      text: normalizedText.slice(0, MAX_EXTRACTED_TEXT),
      truncated: normalizedText.length > MAX_EXTRACTED_TEXT,
    });
  } catch (error) {
    console.error('[documents] document text extraction failed:', error);
    return NextResponse.json(
      { success: false, error: 'Could not read this document. Try a text-based PDF or DOCX file.' },
      { status: 422 }
    );
  }
}
