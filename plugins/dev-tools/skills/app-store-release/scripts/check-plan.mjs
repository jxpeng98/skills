import { readFileSync } from 'node:fs';

function segmentsMatch(template, path) {
  const segments = path.split('/');
  const expected = template.split('/');
  return segments.length === expected.length && expected.every((part, index) =>
    part === segments[index] || (/^\{[^{}]+\}$/.test(part) && segments[index].length > 0));
}

function checkPlan(spec, plan) {
  if (!spec.paths || !Array.isArray(plan?.requests)) {
    throw new Error('Expected OpenAPI paths and a plan with a requests array.');
  }
  const templates = Object.keys(spec.paths);
  for (const [index, request] of plan.requests.entries()) {
    if (typeof request?.path !== 'string' || typeof request.method !== 'string' ||
        !request.path.startsWith('/') || request.path.startsWith('//')) {
      throw new Error(`Request ${index + 1} requires a method and an API path.`);
    }
    const path = request.path.split(/[?#]/, 1)[0];
    const route = Object.hasOwn(spec.paths, path) ? path : templates.find(t => segmentsMatch(t, path));
    if (!route || !Object.hasOwn(spec.paths[route], request.method.toLowerCase()) ||
        !['GET', 'POST', 'PATCH', 'DELETE', 'PUT', 'HEAD', 'OPTIONS', 'TRACE'].includes(request.method)) {
      throw new Error(`Request ${index + 1}: unknown operation ${request.method} ${path}`);
    }
  }
}

try {
  const args = process.argv.slice(2);
  if (args.length !== 2) throw new Error('Usage: check-plan.mjs OPENAPI.json PLAN.json');
  const [spec, plan] = args.map(path => JSON.parse(readFileSync(path, 'utf8')));
  checkPlan(spec, plan);
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
