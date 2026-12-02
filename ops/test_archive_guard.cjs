"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const code = fs.readFileSync("ops/8et_archive_guard.gs","utf8");
let size = 1000;
const sheets=[
  {getMaxRows:()=>size,getMaxColumns:()=>23},
  {getMaxRows:()=>1000,getMaxColumns:()=>26}
];
const sandbox={
  console,Date,JSON,Number,isFinite,
  SpreadsheetApp:{openById:(id)=>({
    getSheets:()=>sheets
  })}
};
vm.createContext(sandbox);
vm.runInContext(code,sandbox,{filename:"8et_archive_guard.gs",timeout:1000});
const b=sandbox.e8etRawStorageBudget_();
assert.equal(b.usedCells,49000);
assert.equal(b.pauseRaw,false);
assert.equal(b.warn,false);
assert.equal(sandbox.e8etRawGuardTime_("2026-11-30T00:00:00Z"),
  Date.parse("2026-11-30T00:00:00Z"));
assert.ok(Number.isNaN(sandbox.e8etRawGuardTime_("invalid")));
assert.equal(sandbox.e8etRawGuardHex_([-1,0,1]),"ff0001");
assert.equal(sandbox.e8etRawGuardJsonValue_(new Date("2026-11-30T00:00:00Z")),
  "2026-11-30T00:00:00.000Z");
const picked={provider:"FONBET",linkedPublishedPick:true,quote:2.1,
 eventId:"ev",marketId:"m",selectionId:"s",quoteTime:"2026-12-02T00:00:00Z"};
assert.equal(sandbox.e8etQuoteShouldPersist_(picked),true);
assert.equal(sandbox.e8etQuoteShouldPersist_({...picked,linkedPublishedPick:false}),false);
assert.equal(sandbox.e8etQuoteShouldPersist_({...picked,quote:1}),false);
assert.equal(sandbox.e8etQuoteShouldPersist_({...picked,quoteTime:""}),false);
size=820000;
sandbox.E8ET_RAW_BUDGET_CACHE_=null;
assert.equal(sandbox.e8etRawStorageBudget_().pauseRaw,true);
assert.equal(sandbox.e8etQuoteShouldPersist_(picked),false);
assert.ok(code.includes("Utilities.ungzip(file.getBlob())"));
assert.ok(code.includes("if (JSON.stringify(sourceNow) !== JSON.stringify(values))"));
assert.ok(!code.includes("ScriptApp.newTrigger"));
console.log("8ET archive guard offline safety checks passed");
