/*
 * 8ET RAW QUOTE ARCHIVE GUARD — DROP-IN, NOT AUTO-INSTALLED.
 * Apps Script V8. Does not create triggers, settle matches or publish picks.
 *
 * Integration in EXISTING central Code.gs (after reviewed backup):
 *   if (e8etQuoteShouldPersist_({provider: item.source,
 *         linkedPublishedPick: Boolean(item.linkedPublishedPick),
 *         quote: item.odds, eventId: item.eventId,
 *         marketId: item.marketId, selectionId: item.selectionId,
 *         quoteTime: item.quoteTime})) {
 *      // existing bounded quote writer, NOT the published-pick ledger
 *   }
 *   // At the end of the existing central tick, subject to time budget:
 *   e8etArchiveGuardTick_();
 *
 * Do not wrap published predictions or settlement writes in the raw quote gate.
 * Call the guard once per existing central cycle; never create a second trigger.
 */
var E8ET_RAW_BUDGET_CACHE_ = null;
var E8ET_RAW_GUARD_CONFIG = Object.freeze({
  spreadsheetId: '1gkMvl_6dc-L2M63QV6vz9zB3QXA6ab4ooBut0mT7P8g',
  rawTab: '8ET_ЛИНИЯ_30МИН',
  folder: '8ET_QUOTES_ARCHIVE',
  keepHours: 48,
  maxRowsPerRun: 2500,
  maxCells: 20000000,
  warnAt: 0.70,
  stopRawAt: 0.80,
  sourcePolicy: 'PUBLISHED_QUOTES_ONLY'
});

function e8etRawStorageBudget_() {
  var ss = SpreadsheetApp.openById(E8ET_RAW_GUARD_CONFIG.spreadsheetId);
  var used = ss.getSheets().reduce(function(total, tab) {
    return total + tab.getMaxRows() * tab.getMaxColumns();
  }, 0);
  return {
    usedCells: used,
    freeCells: Math.max(0, E8ET_RAW_GUARD_CONFIG.maxCells - used),
    ratio: used / E8ET_RAW_GUARD_CONFIG.maxCells,
    warn: used >= E8ET_RAW_GUARD_CONFIG.maxCells * E8ET_RAW_GUARD_CONFIG.warnAt,
    pauseRaw: used >= E8ET_RAW_GUARD_CONFIG.maxCells * E8ET_RAW_GUARD_CONFIG.stopRawAt
  };
}

function e8etQuoteShouldPersist_(item) {
  // This gate controls RAW snapshots only. Publication and results remain active.
  if (!item || item.linkedPublishedPick !== true) return false;
  if (!item.provider || !item.eventId || !item.marketId ||
      !item.selectionId || !item.quoteTime) return false;
  var quote = Number(item.quote);
  if (!isFinite(quote) || quote <= 1) return false;
  if (!E8ET_RAW_BUDGET_CACHE_) E8ET_RAW_BUDGET_CACHE_ = e8etRawStorageBudget_();
  return !E8ET_RAW_BUDGET_CACHE_.pauseRaw;
}

function e8etRawGuardTime_(value) {
  if (value instanceof Date) return value.getTime();
  var parsed = Date.parse(String(value || ''));
  return isFinite(parsed) ? parsed : NaN;
}

function e8etRawGuardJsonValue_(value) {
  if (value instanceof Date) return value.toISOString();
  return value == null ? '' : value;
}

function e8etRawGuardHex_(bytes) {
  return bytes.map(function(n) {
    return ('0' + (n & 255).toString(16)).slice(-2);
  }).join('');
}

function e8etRawGuardFolder_() {
  var props = PropertiesService.getScriptProperties();
  var key = '8ET_RAW_ARCHIVE_FOLDER_ID';
  var saved = props.getProperty(key);
  if (saved) {
    try { return DriveApp.getFolderById(saved); } catch (ignore) {}
  }
  var iter = DriveApp.getFoldersByName(E8ET_RAW_GUARD_CONFIG.folder);
  var folder;
  if (iter.hasNext()) {
    folder = iter.next();
    if (iter.hasNext()) throw new Error('AMBIGUOUS_ARCHIVE_FOLDER');
  } else {
    folder = DriveApp.createFolder(E8ET_RAW_GUARD_CONFIG.folder);
  }
  props.setProperty(key, folder.getId());
  return folder;
}

function e8etRawGuardLog_(record) {
  // No tokens, credentials or banking data in these logs.
  console.log('8ET_ARCHIVE_GUARD ' + JSON.stringify(record));
}

function e8etArchiveGuardDryRun_() {
  // Read only. Call once after integration, before enabling automatic retention.
  var cfg = E8ET_RAW_GUARD_CONFIG;
  var ss = SpreadsheetApp.openById(cfg.spreadsheetId);
  var sheet = ss.getSheetByName(cfg.rawTab);
  if (!sheet) throw new Error('RAW_SHEET_NOT_FOUND');
  var lastRow = sheet.getLastRow();
  if (lastRow <= 2) return {oldRows:0, lastRow:lastRow, budget:e8etRawStorageBudget_()};
  var n = Math.min(cfg.maxRowsPerRun, lastRow-2);
  var ages = sheet.getRange(2,1,n,1).getValues();
  var cutoff = Date.now() - cfg.keepHours * 3600000;
  var oldRows = 0;
  for (var i=0; i<ages.length; i++) {
    var t = e8etRawGuardTime_(ages[i][0]);
    if (!isFinite(t) || t >= cutoff) break;
    oldRows++;
  }
  return {oldRows:oldRows, retainedMinimumHours:cfg.keepHours,
          lastRow:lastRow, budget:e8etRawStorageBudget_(), mode:'READ_ONLY'};
}

function e8etArchiveGuardTick_() {
  var cfg = E8ET_RAW_GUARD_CONFIG;
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return {ok:false,reason:'BUSY'};
  try {
    var ss = SpreadsheetApp.openById(cfg.spreadsheetId);
    var tab = ss.getSheetByName(cfg.rawTab);
    if (!tab) throw new Error('RAW_SHEET_NOT_FOUND');
    var initialLast = tab.getLastRow();
    if (initialLast <= 2) return {ok:true,reason:'NOTHING_TO_ARCHIVE'};
    var cols = tab.getLastColumn();
    if (cols < 20 || cols > 30) throw new Error('RAW_SCHEMA_CHANGED');
    var maximum = Math.min(cfg.maxRowsPerRun, initialLast - 2);
    var cutoff = Date.now() - cfg.keepHours * 3600000;
    var timestamps = tab.getRange(2, 1, maximum, 1).getValues();
    var count = 0;
    var lastTs = null;
    for (var i = 0; i < timestamps.length; i++) {
      var t = e8etRawGuardTime_(timestamps[i][0]);
      // Stop on gaps or invalid dates. Never guess which noncontiguous rows are old.
      if (!isFinite(t) || t >= cutoff) break;
      count++;
      lastTs = t;
    }
    if (!count) return {ok:true,reason:'NO_VERIFIED_OLD_PREFIX',
                        budget:e8etRawStorageBudget_()};
    var range = tab.getRange(2, 1, count, cols);
    var formulas = range.getFormulas();
    if (formulas.some(function(row) { return row.some(function(v) { return Boolean(v); }); }))
      throw new Error('RAW_ARCHIVE_HAS_FORMULAS_ABORT');
    var values = range.getValues().map(function(row) {
      return row.map(e8etRawGuardJsonValue_);
    });
    var header = tab.getRange(1, 1, 1, cols).getDisplayValues()[0];
    if (values.length !== count) throw new Error('ARCHIVE_ROW_COUNT_CHANGED');
    var payload = JSON.stringify({
      format:'8et-raw-quotes-v1', spreadsheetId:cfg.spreadsheetId,
      sheet:cfg.rawTab, columns:header,
      firstRow:2, rowCount:count, rows:values
    });
    var digest = e8etRawGuardHex_(Utilities.computeDigest(
      Utilities.DigestAlgorithm.SHA_256,payload,Utilities.Charset.UTF_8));
    var gzipBlob = Utilities.gzip(
      Utilities.newBlob(payload, 'application/json', '8et-raw-quotes.json'));
    var name = '8et-quotes-' + digest.slice(0,24) + '.json.gz';
    gzipBlob.setName(name);
    var folder = e8etRawGuardFolder_();
    var iterator = folder.getFilesByName(name);
    var file = iterator.hasNext() ? iterator.next() : folder.createFile(gzipBlob);
    // Compare the entire archived gzip byte stream with the computed original.
    var originalBytes = gzipBlob.getBytes();
    var storedBytes = file.getBlob().getBytes();
    var srcHash = e8etRawGuardHex_(Utilities.computeDigest(
      Utilities.DigestAlgorithm.SHA_256, originalBytes));
    var storedHash = e8etRawGuardHex_(Utilities.computeDigest(
      Utilities.DigestAlgorithm.SHA_256, storedBytes));
    var recovered = Utilities.ungzip(file.getBlob()).getDataAsString();
    if (!storedBytes.length || recovered !== payload)
      throw new Error('ARCHIVE_READBACK_CHECKSUM_FAILED');
    var manifest = {
      format:'8et-archive-manifest-v1', spreadsheetId:cfg.spreadsheetId,
      tab:cfg.rawTab, fileId:file.getId(), gzipSha256:storedHash,
      rawJsonSha256:digest, rowCount:count,
      oldestTime:String(values[0][0]), newestTime:new Date(lastTs).toISOString(),
      createdAt:new Date().toISOString()
    };
    var manifestName = name + '.manifest.json';
    var mfiles = folder.getFilesByName(manifestName);
    var manifestFile = mfiles.hasNext() ? mfiles.next() :
      folder.createFile(manifestName, JSON.stringify(manifest), MimeType.PLAIN_TEXT);
    var storedManifest = JSON.parse(manifestFile.getBlob().getDataAsString());
    if (storedManifest.rawJsonSha256 !== digest ||
        storedManifest.rowCount !== count || storedManifest.fileId !== file.getId() ||
        storedManifest.gzipSha256 !== storedHash)
      throw new Error('ARCHIVE_MANIFEST_MISMATCH');
    if (tab.getLastRow() !== initialLast)
      throw new Error('WRITER_CHANGED_LAST_ROW_ABORT_NO_DELETE');
    var sourceNow = tab.getRange(2,1,count,cols).getValues().map(function(row) {
      return row.map(e8etRawGuardJsonValue_);
    });
    if (JSON.stringify(sourceNow) !== JSON.stringify(values))
      throw new Error('SOURCE_CHANGED_ABORT_NO_DELETE');
    tab.deleteRows(2, count);
    var report = {ok:true,archived:count,archiveFileId:file.getId(),
                  manifestId:manifestFile.getId(),digest:digest.slice(0,24),
                  rowsRemaining:tab.getLastRow()};
    e8etRawGuardLog_(report);
    return report;
  } catch (err) {
    e8etRawGuardLog_({ok:false,reason:String(err).slice(0,300)});
    throw err;
  } finally {
    lock.releaseLock();
  }
}
