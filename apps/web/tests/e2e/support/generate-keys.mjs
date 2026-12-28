// Generates a throwaway RSA key pair for browser tests: the API trusts jwks.json, and the
// tests sign access tokens with private.pem, so authenticated flows run without Keycloak.
// Output goes to tests/e2e/.auth/ (git-ignored). Never use these keys outside tests.
import { generateKeyPairSync, randomUUID } from 'node:crypto';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const outDir = join(dirname(fileURLToPath(import.meta.url)), '..', '.auth');
mkdirSync(outDir, { recursive: true });
const { publicKey, privateKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
const kid = randomUUID();
const jwk = { ...publicKey.export({ format: 'jwk' }), kid, alg: 'RS256', use: 'sig' };
writeFileSync(join(outDir, 'jwks.json'), JSON.stringify({ keys: [jwk] }));
writeFileSync(join(outDir, 'private.pem'), privateKey.export({ format: 'pem', type: 'pkcs8' }));
writeFileSync(join(outDir, 'kid.txt'), kid);
console.log(`Test signing keys written to ${outDir}`);
