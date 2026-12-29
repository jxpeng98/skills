import { readFileSync } from 'node:fs';

const [operation, ...args] = process.argv.slice(2);
const argsValid = count => args.length === count && args.every(value => value.trim().length > 0);
const [id, platform, version, build] = args;
let data;

if (operation === 'upload' && argsValid(4)) {
  data = {
    type: 'buildUploads',
    attributes: { platform, cfBundleShortVersionString: version, cfBundleVersion: build },
    relationships: { app: { data: { type: 'apps', id } } },
  };
} else if (operation === 'notes' && argsValid(1)) {
  data = { type: 'appStoreVersionLocalizations', id, attributes: { whatsNew: readFileSync(0, 'utf8') } };
} else if (operation === 'build' && argsValid(1)) {
  data = { type: 'builds', id };
} else if (operation === 'beta-group' && argsValid(1)) {
  data = [{ type: 'builds', id }];
} else {
  console.error('Usage: store-body.mjs upload APP_ID PLATFORM VERSION BUILD | notes LOCALE_ID (text on stdin) | build BUILD_ID | beta-group BUILD_ID');
  process.exitCode = 2;
}
if (data) console.log(JSON.stringify({ data }));
