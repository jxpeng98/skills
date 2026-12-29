import { readFileSync } from 'node:fs';
import { parseArgs } from 'node:util';

function itemBody(submissionId, versionId) {
  return { data: {
    type: 'reviewSubmissionItems',
    relationships: {
      reviewSubmission: { data: { type: 'reviewSubmissions', id: submissionId } },
      appStoreVersion: { data: { type: 'appStoreVersions', id: versionId } },
    },
  } };
}

// Input is the observed items collection of the selected editable draft.
// Omitted relationships and partial collections cannot establish ownership.
function plan(submissionId, versionId, page) {
  if (!Array.isArray(page?.data) || page.links?.next) {
    return { requests: [], reason: 'Read the complete items collection first.' };
  }
  if (page.data.some(item => item?.type !== 'reviewSubmissionItems' ||
      item.relationships?.appStoreVersion?.data?.type !== 'appStoreVersions' ||
      item.relationships.appStoreVersion.data.id !== versionId)) {
    return { requests: [], reason: 'Resolve the other or unidentified draft items with the owner.' };
  }
  if (page.data.length) return { requests: [], reason: 'The requested version is already attached.' };
  return { requests: [
    { method: 'POST', path: '/v1/reviewSubmissionItems', body: itemBody(submissionId, versionId) },
    { method: 'GET', path: `/v1/reviewSubmissions/${encodeURIComponent(submissionId)}/items` },
  ], reason: 'Attach the version and verify the saved draft items.' };
}

function main() {
  const { positionals } = parseArgs({ allowPositionals: true });
  const [action, submissionId, versionId] = positionals;
  if (submissionId?.trim() && versionId?.trim() && positionals.length === 3) {
    if (action === 'item') return itemBody(submissionId, versionId);
    if (action === 'plan') return plan(submissionId, versionId, JSON.parse(readFileSync(0, 'utf8')));
  }
  if (action === 'submit' && submissionId?.trim() && positionals.length === 2) {
    return { data: { type: 'reviewSubmissions', id: submissionId, attributes: { submitted: true } } };
  }
  throw new Error('Usage: review-body.mjs item|plan SUBMISSION_ID VERSION_ID | submit SUBMISSION_ID. For plan, pass current draft items JSON on stdin.');
}

try {
  console.log(JSON.stringify(main()));
} catch (error) {
  console.error(error instanceof SyntaxError ? 'Expected a JSON items collection on stdin.' : error.message);
  process.exitCode = 2;
}
