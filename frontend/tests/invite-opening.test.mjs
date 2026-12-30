import test from 'node:test';
import assert from 'node:assert/strict';
import {decodeInvitation,readPendingInvitation,withOpeningProof} from '../src/invite-opening.ts';

test('opening proof is created once, scoped to the exact entry and retained across reload',()=>{
  const token='a'.repeat(43), entryId=crypto.randomUUID();
  const p={...decodeInvitation(token,'my-toys'),entryId};
  const opening=withOpeningProof(p);
  assert.match(opening.openingProof,/^[0-9a-f]{64}$/);
  assert.equal(withOpeningProof(opening),opening);
  assert.deepEqual(readPendingInvitation(JSON.stringify(opening),entryId),opening);
  assert.equal(readPendingInvitation(JSON.stringify(opening),crypto.randomUUID()),null);
  assert.equal(readPendingInvitation(JSON.stringify(opening)),null);
  assert.notEqual(withOpeningProof(p).openingProof,opening.openingProof);
});
test('legacy prior pending invites recover only within their legacy entry; bad proof is not copied',()=>{
  const p=decodeInvitation('A'.repeat(43),'my-toys');
  assert.deepEqual(readPendingInvitation(JSON.stringify({...p,openingProof:'bad',ignored:'secret'})),p);
  assert.equal(readPendingInvitation(JSON.stringify(p),'another-entry'),null);
  assert.equal(readPendingInvitation('broken'),null);
  assert.equal(decodeInvitation('short','my-toys'),null);
});
