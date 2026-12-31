import {test} from 'node:test';
import assert from 'node:assert/strict';
import {defaultPreviewSelection,validPreviewSelection,togglePreviewCandidate,previewStillCurrent} from '../src/unit-preview-state.ts';
import {readingReceiptMatches} from '../src/reading-candidates.ts';
import {workbookReceiptMatches} from '../src/workbook-candidates.ts';
const available={reading:['r1','r2','r3'],workbook:['w1','w2','w3'],readingCapacity:2,workbookCapacity:1,goalEmpty:true};
test('preselects only available bounded append-only candidates; supports explicit deselection',()=>{
 const s=defaultPreviewSelection(available);
 assert.deepEqual([...s.reading],['r1','r2']);assert.deepEqual([...s.workbook],['w1']);assert.ok(s.goal);
 assert.ok(validPreviewSelection(s,available));
 assert.ok(!validPreviewSelection(togglePreviewCandidate(s,'reading','r3',true),available));
 const next=togglePreviewCandidate(s,'reading','r2',false);
 assert.ok(validPreviewSelection(next,available));assert.deepEqual([...s.reading],['r1','r2']);
 assert.ok(!validPreviewSelection({...next,workbook:new Set(['unknown'])},available));
});
test('goal only when blank, unknown/empty selection fails, stale identity is not current',()=>{
 const existingGoal={...available,goalEmpty:false};
 assert.equal(defaultPreviewSelection(existingGoal).goal,false);
 assert.ok(!validPreviewSelection({...defaultPreviewSelection(existingGoal),goal:true},existingGoal));
 assert.ok(validPreviewSelection({goal:true,reading:new Set(),workbook:new Set()},available));
 assert.ok(!validPreviewSelection({goal:false,reading:new Set(),workbook:new Set()},available));
 assert.equal(previewStillCurrent('rev1:contentA','rev1:contentB'),false);
 assert.equal(previewStillCurrent('rev1:contentA','rev2:contentA'),false);
 assert.equal(previewStillCurrent('rev1:contentA','rev1:contentA'),true);
});
const base={manifest_id:'pair',manifest_digest:'fixed',source_sha256:'pupil',first_page:1,last_page:1,requires_review:true};
const reading={...base,pages:[{page:1,candidates:[{page:1,question:'What color?',correct:'Blue',alternate:'Red',evidence:'The door is blue.'}]}]};
const workbook={...base,source_sha256:'workbook',pages:[{page:1,candidates:[{label:'1 1.05 Listen and point.',position:0,audio_may_be_required:true,track_locator_suggestion:'1.05'}]}]};
test('both exact-source receipts independently reject swapped revision or malformed candidate',()=>{
 assert.ok(readingReceiptMatches(reading,'pair','fixed','pupil',1,1));
 assert.ok(workbookReceiptMatches(workbook,'pair','fixed','workbook',1,1));
 assert.ok(!readingReceiptMatches({...reading,source_sha256:'workbook'},'pair','fixed','pupil',1,1));
 assert.ok(!readingReceiptMatches({...reading,pages:[{page:1,candidates:[{...reading.pages[0].candidates[0],page:2}]}]},'pair','fixed','pupil',1,1));
 assert.ok(!workbookReceiptMatches({...workbook,manifest_digest:'stale'},'pair','fixed','workbook',1,1));
 assert.ok(!workbookReceiptMatches({...workbook,pages:[{page:1,candidates:[{...workbook.pages[0].candidates[0],track_locator_suggestion:'1.99'}]}]},'pair','fixed','workbook',1,1));
});

test('third source-role selection is bounded independently and excludes unknown pupil activities',()=>{
 const expanded={...available,pupil:['p1','p2'],pupilCapacity:1};
 const s=defaultPreviewSelection(expanded);
 assert.deepEqual([...s.pupil],['p1']);
 assert.ok(validPreviewSelection(s,expanded));
 assert.ok(!validPreviewSelection(togglePreviewCandidate(s,'pupil','p2',true),expanded));
 assert.ok(!validPreviewSelection({...s,pupil:new Set(['workbook'])},expanded));
});

test('pupil track candidates require deliberate opt-in even when capacity is available',()=>{
 const available={reading:[],workbook:[],readingCapacity:0,workbookCapacity:0,pupil:['paper','audio'],pupilDefault:['paper'],pupilCapacity:2,goalEmpty:false};
 const selection=defaultPreviewSelection(available);
 assert.deepEqual([...selection.pupil],['paper']);
 assert.equal(validPreviewSelection(togglePreviewCandidate(selection,'pupil','audio',true),available),true);
});
