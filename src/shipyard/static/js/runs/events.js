// The study view's handlers, kept whole: input, focus, change and click (the runs' actions and the form's)
import {app} from '../app.js';
import {attnAct} from '../attention.js';
import {formCheck} from '../form/check.js';
import {curUnit, errGo, formUnits, markScaling} from '../form/fields.js';
import {autoPrograms, buildOf, loadBuilds, lookPrograms, reloadBuilds, updateBuildParts} from '../form/build.js';
import {PROFILERS, insertIntoScript, insertPlaceholder, jobToggle, profCheck, saveStudy, sharedLoad} from '../form/jobs.js';
import {paintCounts} from '../form/marks.js';
import {exampleFile, renameValue, runTry, scriptTemplate, startNewStudy, valueSlots} from '../form/model.js';
import {paintPhBad} from '../form/phcheck.js';
import {loadPreview, pickRun, runOfUnit, schedulePreview, showFormTab, sourcePreview, stopPreview, testScript, tryExtract, updatePreviewParts} from '../form/preview.js';
import {formChanges, formDirty, readStudyForm, updateFormTabs} from '../form/read.js';
import {addRefValue} from '../form/summary.js';
import {tabBack} from '../lib/keys.js';
import {mT, tT} from '../lib/names.js';
import {findByKey, focusKey, isTextEntry, pressing, unpressed} from '../lib/paint.js';
import {toast, toastError} from '../lib/toast.js';
import {$, api, esc} from '../lib/util.js';
import {cedPaint} from '../lib/widgets.js';
import {go, ovSeenNow, plainClick, syncRoute, view} from '../nav.js';
import {leavePost, loadPlotData, rerenderPlot} from '../plot/tab.js';
import {batchShown} from './batches.js';
import {chooseShown, resolveChosen} from './chosen.js';
import {BAR_ACTS, bulkRun, cellsPre} from './cmdbar.js';
import {loadDataTab} from './data.js';
import {deleteRuns} from './delete.js';
import {askBuildCommits, askRun, askTry, movedPins} from './dialogs.js';
import {buildsOf, countOff, ofBatch, repSay, toRun} from './facts.js';
import {askNever} from './never.js';
import {showRunsAs} from './list.js';
import {matrixChoose} from './matrix.js';
import {loadOvAttn, loadOvLog, ovAttnItem} from './overview.js';
import {loadPost, loadPostPreview, scheduleOutMatches} from './post.js';
import {leaveTab, showRun} from './runtabs.js';
import {bOn, bselKey, chosenKept, loadRun, loadStudyForm, needsBuild, repsDirty, repsNow, resultsAnew, runBuildSel, runBusy, runIn, runMeta, runSettled, runToml, studyTitle} from './study.js';
import {FILES_TAB, brKey, brList, brListHtml, brLoadFile, brOf, brState, formHere, isStd, loadRunLog, logFileQ, renderRun, renderRunInnerKeep, runById, shownKey, stdKey} from './view.js';
import {loadVerify, verifyGate} from './verify.js';
import {loadPoints} from '../points/grid.js';
import {showPoint} from '../points/ptab.js';
import {loadJobs} from '../points/jobs.js';
// A change that draws the form anew (a value renamed …) waits for where the focus goes (Tab, a click): drawn then, the
// focus kept there, so what is typed next goes in; or after 0 ms, the focus going nowhere. Read from app.runForm
// meanwhile, which has the change (readStudyForm draws it first). A button pressed: after its click (lib/paint.js).
const drawPending = () => { if (app.sfPending) flushRender(); };
function deferRender() { clearTimeout(app.sfPending); app.sfPending = setTimeout(() => unpressed(drawPending), 0); }
// Several job scripts (a code's builds that run alone, a run group): this one's shown
export function showScriptUnit(key) {
  app.runForm = readStudyForm(); app.sfScriptCode = key;
  pickRun(runOfUnit(app.runPrev, curUnit(app.runForm), app.runPrev && app.runPrev.pick));
  app.runProgs.build = null; app.runProgs.out = null; app.runProgs.key = null;
  app.runForm.script = (app.runForm.scripts || {})[key] ?? app.runForm.script;
  renderRunInnerKeep(); autoPrograms(); return schedulePreview(100);
}
export function flushRender(opts = {}) {
  clearTimeout(app.sfPending); app.sfPending = null;
  renderRunInnerKeep(opts); schedulePreview(100);
}
export function wireFormFocus() {
  let downAt = 0;  // (a click in a field: its caret was put in the copy that goes: at the end of the new one instead)
  document.addEventListener('pointerdown', ev => { downAt = isTextEntry(ev.target) ? Date.now() : 0; }, true);
  document.addEventListener('focusin', () => { if (app.sfPending && !pressing()) flushRender({caretEnd: Date.now() - downAt < 300}); }, true);
  document.addEventListener('click', ev => {  // (a box clicked out of a field: the form drawn with that field's change, then the click on the box as it is now)
    const v = $('#run-view'), k = app.sfPending && /^(checkbox|radio)$/.test(ev.target.type) ? focusKey(ev.target, v) : null;
    if (!k) return;
    ev.stopImmediatePropagation(); ev.preventDefault();
    flushRender();
    const now = findByKey(v, k);
    if (now) now.click();
  }, true);
}
// Another tab of the study (a click, Verify first; run:ID a run's tab): its changes not saved asked first (false: refused, it
// stays), then in the URL, its data loaded; Runs as it was scrolled when left
export async function showRunTab(tab) {
  if (app.runTab === 'settings' && tab !== 'settings' && formDirty() && !confirm('Discard the changes you have not saved?')) { tabBack('rtab'); return false; }
  if (app.runTab === 'settings' && tab !== 'settings') { app.runFormFor = undefined; app.runFormDirty = false; }
  if (['process', 'plot'].includes(app.runTab) && !['process', 'plot'].includes(tab) && !leavePost()) { tabBack('rtab'); return false; }
  if (tab.startsWith('run:')) { await showRun(+tab.slice(4)); return true; }
  if (tab.startsWith('pt:')) { await showPoint(tab.slice(3)); return true; }
  leaveTab(); app.runTab = tab; app.runMore = false; syncRoute();
  if (tab === 'settings' && app.runFormFor !== app.runSel) { renderRun(); await loadStudyForm(); }
  if (tab === 'process' && (!app.runPost || app.runPost.name !== app.runSel)) { renderRun(); await loadPost(); return true; }
  if (tab === 'plot') {
    const there = app.runPost && app.runPost.name === app.runSel && app.runPlot;
    if (!there) app.runPost = null;
    renderRun(); await (there ? loadPlotData() : loadPost());
    return true;
  }
  if (tab === 'points') { renderRun(); await loadPoints(true); renderRun(); return true; }
  if (tab === 'jobs') { renderRun(); await loadJobs(true); renderRun(); return true; }
  if (tab === 'runs') { renderRun(); if (app.tabScroll.runs != null) window.scrollTo(0, app.tabScroll.runs); return true; }
  if (tab === 'verify') { renderRun(); await loadVerify(); return true; }
  if (tab === 'overview') { renderRun(); await Promise.all([loadVerify(false), loadOvAttn(), loadOvLog(app.runSel, true)]); renderRun(); return true; }  // (its Verify line, Needs attention, its log: as they are now)
  renderRun();
  if (tab === 'process' || tab === 'results') await loadDataTab();  // (the runs chosen meanwhile, in another tab)
  return true;
}
// (what Try or Run submitted, said; seen among all the runs: one batch's shown no more)
function queued(r) {
  toast(`${r.runs} run(s) queued${r.builds.length ? `, ${r.builds.length} build job(s)` : ''}${r.skipped ? `, ${r.skipped} skipped (problems)` : ''}${r.never ? `, ${r.never} never run (left out)` : ''}`);
  if (app.runBatch != null) { app.runBatch = null; syncRoute(); }
}
export function wireRunView() {
  $('#run-view').addEventListener('input', ev => {
    if ((ev.target.id === 'br-q' || ev.target.id === 'br-deep') && app.runBr) {  // (the names shown: at once in the directory; below too: asked, after a pause)
      if (ev.target.id === 'br-q') app.runBr.q = ev.target.value; else app.runBr.deep = ev.target.checked;
      const show = () => { const l = $('#br-list'); if (l) l.innerHTML = brListHtml(); };
      show();
      clearTimeout(app.runBr.timer);
      if (app.runBr.deep && app.runBr.q.trim() || ev.target.id === 'br-deep' || (app.runBr.data && app.runBr.data.q)) { const B = app.runBr; B.timer = setTimeout(async () => { await brList(); if (app.runBr === B) show(); }, 400); }
      return;
    }
    if (ev.target.id === 'sf-trytext') { runTry.text = ev.target.value; return; }
    if (ev.target.id === 'sf-tryfile') { runTry.file = ev.target.value; return; }
    if (ev.target.closest('.notform')) return;
    if (!ev.target.closest('#study-form') || !app.runForm) return;  // (the form loading anew: drawn again once loaded)
    if (/^scaling\.(counts|size)$/.test(ev.target.dataset.s || '')) markScaling(ev.target);
    if (ev.target.closest('[data-srow="outputs"]')) scheduleOutMatches();
    if (ev.target.matches('textarea[data-s="script"], textarea[data-j="script"]')) paintPhBad(ev.target.closest('.jbody'));  // (its placeholders no run has)
    if (ev.target.matches('[data-srow="files"] [data-r="fill"]')) {  // (filled in: its placeholders marked too)
      const ta = ev.target.closest('[data-srow]').querySelector('textarea.ced-ta[data-r="text"]');
      if (ta) { if (ev.target.checked) ta.dataset.hlmark = 'study'; else delete ta.dataset.hlmark; cedPaint(ta); }
    }
    if (ev.target.closest('[data-bcode]')) {  // (other changes to the build: other builds, their state)
      reloadBuilds(); updateBuildParts(); }
    app.runFormDirty = true;  // (the head follows: updateFormTabs)
    paintCounts();
    const mv = ev.target.closest('[data-mvals]');  // (a script on the source: the values it is given)
    if (mv) mv.querySelector('summary').textContent = [...mv.querySelectorAll('[data-mv]:checked')].map(x => x.value).join(', ') || 'no values';
    updateFormTabs();
    formCheck.kick(); schedulePreview();
  });
  $('#run-view').addEventListener('focusin', ev => {
    const t = ev.target;
    if (!t.isConnected) return;  // (the form drawn anew as the focus came: the field focused is the new one's)
    if (t.closest('#study-form') && !t.closest('#sf-ph') && (t.tagName === 'TEXTAREA' || (t.tagName === 'INPUT' && t.type === 'text'))) app.runLastField = t;
  });
  $('#run-view').addEventListener('mousedown', ev => { if (ev.target.closest('[data-ph], [data-wname]')) ev.preventDefault(); });  // (the field keeps its cursor)
  $('#run-view').addEventListener('change', ev => {
    const t = ev.target;
    if (t.matches('[data-resfilter]')) { app.runResTarget = t.value; return renderRun(); }
    if (t.matches('[data-reps]')) {  // (warm-up and/or repeat runs: at least one)
      app.runReps = {...repsNow(), [t.dataset.reps]: t.checked};
      if (!app.runReps.warm && !app.runReps.rep) app.runReps[t.dataset.reps === 'warm' ? 'rep' : 'warm'] = true;
      if (!repsDirty()) app.runReps = null;
      if (app.runTab === 'process') return loadPostPreview();
      return app.runTab === 'plot' ? rerenderPlot() : renderRun();
    }
    if (t.id === 'sf-pick') {
      const [target, slug, rep] = t.value.split(' ').map(decodeURIComponent);
      app.runPrevPick = {target, slug, rep: +rep}; app.runTest = null;
      return loadPreview();
    }
    if (t.id === 'sf-tryfile') { runTry.file = t.value; return; }
    if (t.matches('[data-omrun], [data-shsel], #sf-ptq, [data-ptbad]')) return;  // (the Output tab's run looked at, shared directories ticked, the points' table: not the form)
    if (t.id === 'sf-trysrc') { runTry.src = t.value; runTry.out = null; app.runForm = readStudyForm(); return renderRunInnerKeep(); }
    if (t.closest('#study-form') && !formHere()) return;  // (a field left as its form goes: discarded, or drawn again once loaded)
    if (t.closest('#study-form')) {
      app.runFormDirty = true;
      if (t.matches('[data-jm]')) {  // (a machine to a job script: out of the one that had it; unticked: to job script 1)
        app.runForm = readStudyForm();
        const k = +t.dataset.job, m = t.dataset.jm;
        app.runForm.jobs.forEach((j, i) => { if (i + 1 !== k || !t.checked) j.machines = j.machines.filter(x => x !== m); });
        if (k && t.checked) app.runForm.jobs[k - 1].machines.push(m);
        app.jobPickOpen = k;
        renderRunInnerKeep(); schedulePreview();
        return;
      }
      if (t.matches('[data-srow=axes] [data-r=one_run], [data-srow=axes] [data-r=zip]')) {  // (paired values: in one run together)
        const i = [...document.querySelectorAll('#study-form [data-srow=axes]')].indexOf(t.closest('[data-srow=axes]'));
        const untouched = app.runForm && app.runForm.script === app.runForm._tmpl;  // (the example as it was: it follows)
        app.runForm = readStudyForm();
        const a = app.runForm.axes[i], on = t.matches('[data-r=one_run]') ? a.one_run : app.runForm.axes.some(x => x !== a && x.zip && x.zip === a.zip && x.one_run) || a.one_run;
        if (a.zip) app.runForm.axes.forEach(x => { if (x.zip === a.zip) x.one_run = on; });
        if (untouched && app.runForm.script === app.runForm._tmpl) app.runForm.script = app.runForm._tmpl = scriptTemplate(app.runForm);
        return deferRender();
      }
      if (t.matches('[data-s=code], [data-sl=codes], [data-sl^="variants:"], [data-tg], [data-s="scaling.kind"], [data-s="scaling.over"], [data-srow=axes] [data-r=name], [data-sl=variants], [data-srow=uses] select, [data-srow=scripts] select, [data-srow=extract] [data-r=how], [data-s="profile.tool"], [data-j="profile.tool"], [data-srow=outputs] input, [data-s="one_script"]')) {
        const untouched = app.runForm && app.runForm.script === app.runForm._tmpl;
        const oldOuts = ((app.runForm && app.runForm.outputs) || []).map(o => (o.name || '').trim() || (o.path || '').trim());
        const oldSlots = new Map(app.runForm ? valueSlots(app.runForm) : []);
        app.runForm = readStudyForm();
        if (t.matches('[data-s="profile.tool"]')) app.runForm.profile.command = (PROFILERS[app.runForm.profile.tool] || [])[1] || '';  // (its usual command, to adjust)
        if (t.matches('[data-j="profile.tool"]')) { const pj = app.runForm.jobs[+t.closest('[data-jcard]').dataset.jcard - 1].profile; pj.command = (PROFILERS[pj.tool] || [])[1] || ''; }
        if (t.matches('[data-s="scaling.over"], [data-srow=axes] [data-r=name]')) {  // (a renamed value: what uses it follows)
          const now = valueSlots(app.runForm), taken = new Set(now.map(([, n]) => n));
          for (const [slot, b] of now) {
            const a = oldSlots.get(slot);
            if (a && b && a !== b && /^[A-Za-z_]\w*$/.test(b) && now.filter(([, n]) => n === b).length === 1 && !taken.has(a)) renameValue(app.runForm, a, b);
          }
        }
        if (t.matches('[data-s="scaling.over"]') && !(app.runForm.tasks || '').trim() && /gpu/i.test(app.runForm.scaling.over || '')) app.runForm.tasks = `{${app.runForm.scaling.over.trim()}}`;  // (one task per GPU)
        if (t.closest('[data-srow=outputs]')) {  // (a renamed output file: the values taken from it follow)
          const i = [...document.querySelectorAll('[data-srow=outputs]')].indexOf(t.closest('[data-srow=outputs]')), o = app.runForm.outputs[i];
          const was = oldOuts[i], now = o && ((o.name || '').trim() || (o.path || '').trim());
          if (was && now && was !== now) (app.runForm.extract || []).forEach(e => { if (e.file === was) e.file = now; });
        }
        if (untouched && app.runForm.script === app.runForm._tmpl) app.runForm.script = app.runForm._tmpl = scriptTemplate(app.runForm);
        return deferRender();
      }
      paintCounts();
      updateFormTabs(); formCheck.kick();
      return schedulePreview();
    }
    if (t.dataset.bsel !== undefined) { t.checked ? runBuildSel.add(t.dataset.bsel) : runBuildSel.delete(t.dataset.bsel); renderRun(); }
    else if (t.hasAttribute('data-bsel-all')) {
      for (const b of (app.runData && app.runData.builds || []).filter(b => bOn(b) && (needsBuild(b) || !t.checked))) t.checked ? runBuildSel.add(bselKey(b)) : runBuildSel.delete(bselKey(b));
      renderRun();
    }
    else if (t.id === 'run-on' || t.matches('[data-onfilter]')) { app.runOn = t.value; renderRun(); }
  });
  document.addEventListener('click', ev => {  // (a dropdown of several values closes on a click outside it)
    document.querySelectorAll('details[data-mvals][open]').forEach(d => { if (!d.contains(ev.target)) d.open = false; });
  });
  $('#run-view').addEventListener('click', async ev => {
    const t = ev.target;
    if (app.runTab === 'runs' && matrixChoose(ev)) return;  // (a tick; a cell not run, clicked; Ctrl/Cmd-click)
    const tb = t.closest('[data-rtab]');
    if (tb) return showRunTab(tb.dataset.rtab);
    const oa = t.closest('[data-ovattn]'), ox = oa && ovAttnItem(oa.closest('[data-ovitem]').dataset.ovitem);
    if (ox) {  // (the Overview's Needs attention: as Activity's; then asked anew)
      await attnAct(ox, oa.dataset.ovattn, oa);
      await loadOvAttn(true);
      return renderRun();
    }
    if (t.closest('[data-ovseen]')) { await ovSeenNow(t.closest('[data-ovseen]')); return renderRun(); }  // (Since you last looked: seen now)
    if (t.closest('a[data-ovhist]') && plainClick(ev)) {  // (all of its history: Settings → History)
      ev.preventDefault();
      app.runHistOpen = app.runSel;
      if (app.runFormFor === app.runSel && runToml && runToml.name === app.runSel) { app.runHistOpen = null; runToml.hist = true; runToml.on = false; }
      return showRunTab('settings');
    }
    const om = t.closest('a[data-ovon]');
    if (om && plainClick(ev)) { ev.preventDefault(); app.runOn = om.dataset.ovon; return showRunTab('runs'); }  // (By machine: Runs, that one only)
    if (t.closest('[data-rnew-cancel]')) {
      if (formDirty() && !confirm('Discard the new study?')) return;
      app.runNew = false; app.runFormDirty = false; syncRoute(); return renderRun();
    }
    if (t.closest('[data-rglob]')) {
      try { const r = await api('/api/studies/glob', {glob: $('#rglob').value}); runMeta.locations = r.locations; toast('Added to the configuration'); }
      catch (e) { toastError(e); }
      return loadRun(true);
    }
    const eg = t.closest('[data-errgo]');
    if (eg) return errGo(JSON.parse(eg.dataset.errgo));
    const vr = t.closest('[data-vrow]');
    if (vr) {  // (Summary, used via {C}: C's row; What varies, and N more: the value's row there)
      if (vr.dataset.sftab && app.runFormTab !== vr.dataset.sftab && $('#study-form')) showFormTab(vr.dataset.sftab);
      const row = [...document.querySelectorAll('#sf-summary tr[data-vname]')].find(r => r.dataset.vname === vr.dataset.vrow);
      if (row) { row.scrollIntoView({block: 'center'}); row.classList.remove('flash'); void row.offsetWidth; row.classList.add('flash'); app.sfLit = {name: vr.dataset.vrow, until: Date.now() + 1200}; }
      return;
    }
    const sft = t.closest('[data-sftab]');
    if (sft && $('#study-form')) {
      showFormTab(sft.dataset.sftab);
      return;
    }
    if (t.closest('[data-ssrcprev]') && $('#study-form')) {
      app.runPrevTab = 'source'; showFormTab('preview');
      return sourcePreview();
    }
    if (t.closest('[data-ssrctry]')) return sourcePreview();
    const smode = t.closest('[data-sfmode]');
    if (smode && $('#study-form')) {  // (one job script for all, or one per code's builds alone and per run group)
      app.runForm = readStudyForm();
      const one = smode.dataset.sfmode === 'one';
      if (one && !app.runForm.one_script) {  // (the one shown stays: the others are dropped, asked first when they differ)
        const others = Object.entries(app.runForm.scripts || {}).filter(([, x]) => x.replace(/\s+$/, '') !== (app.runForm.script || '').replace(/\s+$/, ''));
        if (others.length && !confirm(`One job script for all: the one shown (${curUnit(app.runForm).label}) is kept, the job script${others.length > 1 ? 's' : ''} of ${others.map(([k]) => (formUnits(app.runForm).find(u => u.key === k) || {label: k}).label).join(', ')} dropped. Go on?`)) return;
        delete app.runForm.scripts; app.runForm.one_script = true;
      } else if (!one && app.runForm.one_script) {  // (each starts as the one)
        app.runForm.one_script = false; app.runForm.scripts = Object.fromEntries(formUnits(app.runForm).map(u => [u.key, app.runForm.script]));
      }
      renderRunInnerKeep(); return schedulePreview(100);
    }
    const scd = t.closest('[data-sfscode], [data-sfscopy]');
    if (scd && $('#study-form')) {  // (several codes: another code's job script, or a copy of it in the one shown)
      app.runForm = readStudyForm();
      if (scd.dataset.sfscode !== undefined) return showScriptUnit(scd.dataset.sfscode);
      app.runForm.script = (app.runForm.scripts || {})[scd.dataset.sfscopy] ?? app.runForm.script; if (app.runForm.scripts) app.runForm.scripts[curUnit(app.runForm).key] = app.runForm.script;
      renderRunInnerKeep(); autoPrograms(); return schedulePreview(100);
    }
    if (t.closest('[data-sprogs]')) return lookPrograms();
    const spb = t.closest('[data-sprogb]');
    if (spb) { app.runProgs.build = spb.dataset.sprogb; app.runProgs.out = null; app.runProgs.key = null; return lookPrograms(); }
    if (t.closest('[data-sbuild]')) return loadBuilds([]);
    const b1 = t.closest('[data-sbuild1]');
    if (b1) return loadBuilds([b1.dataset.sbuild1.split(' ').map(decodeURIComponent)]);
    if (t.closest('[data-sbreload]')) return loadBuilds();
    const ins = t.closest('[data-ins]');
    if (ins) return insertIntoScript(ins.dataset.ins);
    const ph = t.closest('[data-ph]');
    if (ph) return insertPlaceholder(ph.dataset.ph);
    const wn = t.closest('[data-wname]');  // (a name into the condition of its output file)
    if (wn) return insertPlaceholder(wn.dataset.wname, wn.closest('.owhen').querySelector('[data-r="when"]'), false);
    const ptab = t.closest('[data-sptab]');
    if (ptab) { app.runPrevTab = ptab.dataset.sptab; return updatePreviewParts(); }
    const pm = t.closest('[data-spickm]');
    if (pm) { const [target, slug, rep] = pm.dataset.spickm.split(' ').map(decodeURIComponent); app.runPrevPick = {target, slug, rep: +rep}; app.runTest = null; return loadPreview(); }
    if (t.closest('[data-stest]')) return testScript();
    if (t.closest('[data-stry]')) return tryExtract();
    const jtg = t.closest('[data-jtoggle]');
    if (jtg) return jobToggle(+jtg.dataset.jtoggle);
    const spf = t.closest('[data-sprof]');
    if (spf) return profCheck(+spf.dataset.sprof || 0);
    if (t.closest('[data-jadd]')) {  // (another job script: job script 1's to start from, its machines to choose)
      app.runForm = readStudyForm(); app.runFormDirty = true;
      app.runForm.jobs.push({machines: [], script: app.runForm.script || '', tasks: app.runForm.tasks || '', profile: {...(app.runForm.profile || {tool: ''})}});
      app.jobPickOpen = app.runForm.jobs.length; app.jobOpen[app.runForm.jobs.length] = true;
      renderRunInnerKeep();
      return schedulePreview(100);
    }
    const jdel = t.closest('[data-jdel]');
    if (jdel) {
      app.runForm = readStudyForm();
      const k = +jdel.dataset.jdel, j = app.runForm.jobs[k - 1];
      if (j && (j.script || '').trim() !== (app.runForm.script || '').trim() && !confirm(`Remove job script ${k + 1}? Its machines${j.machines.length ? ` (${j.machines.map(tT).join(', ')})` : ''} then run job script 1.`)) return;
      app.runForm.jobs.splice(k - 1, 1); app.runFormDirty = true;
      app.runProf = {}; app.jobPickOpen = null;
      app.jobOpen = Object.fromEntries(Object.entries(app.jobOpen).filter(([i]) => +i !== k).map(([i, o]) => [+i > k ? +i - 1 : +i, o]));
      renderRunInnerKeep();
      return schedulePreview(100);
    }
    if (t.closest('[data-shlist]')) return sharedLoad();
    const shd = t.closest('[data-shdel]');
    if (shd) {
      const m = shd.dataset.shdel, paths = [...document.querySelectorAll('[data-shsel]:checked')].filter(x => x.dataset.shsel === m).map(x => x.value);
      if (!paths.length) return toast('Tick the directories to delete first');
      if (!confirm(`Delete on ${mT(m)}, with all in them:\n${paths.join('\n')}\n\nRuns that read them (a tune cache …) then start without.`)) return;
      return sharedLoad({machine: m, paths});
    }
    const spp = t.closest('[data-sprofput]');
    if (spp) {
      app.runForm = readStudyForm(); app.runFormDirty = true;
      const k = +spp.dataset.sprofput || 0, jb = k ? app.runForm.jobs[k - 1] : app.runForm;
      const sc = jb.script || '';
      const ln = ['{launcher} '].find(x => sc.includes(x));
      jb.script = ln ? sc.replace(ln, ln + '{profile} ') : sc.includes('{prefix}/bin/') ? sc.replace('{prefix}/bin/', '{profile} {prefix}/bin/') : sc.replace(/\n?$/, '\n{profile} # (before the program)\n');
      renderRunInnerKeep();
      return schedulePreview(100);
    }
    const exm = t.closest('[data-sexample]');
    if (exm) {
      app.runForm = readStudyForm(); app.runFormDirty = true;
      if (exm.dataset.sexample === 'script') {
        const tmpl = scriptTemplate(app.runForm, app.runForm.one_script && formUnits(app.runForm).length > 1 ? null : curUnit(app.runForm));
        if (app.runForm.script.trim() && app.runForm.script !== app.runForm._tmpl && app.runForm.script !== tmpl && !confirm('Replace the job script by the example?')) return;
        app.runForm.script = app.runForm._tmpl = tmpl;
      } else {
        const x = exampleFile(app.runForm);
        while ((app.runForm.files || []).some(f => f.name === x.name)) x.name = x.name.replace(/(\d*)\.txt$/, (m, n) => `${(+n || 1) + 1}.txt`);
        app.runForm.files = [...(app.runForm.files || []), x];
      }
      renderRunInnerKeep();
      return schedulePreview(100);
    }
    if (t.closest('[data-sbranches]')) {
      app.runForm = readStudyForm(); app.runFormDirty = true;
      const names = new Set((app.runForm.axes || []).map(a => a.name.trim())), refs = ((runMeta.codes || {})[app.runForm.code] || {}).refs || [];
      let n = 'BRANCH'; for (let i = 2; names.has(n); i++) n = 'BRANCH' + i;
      const c = app.runForm.code, was = buildOf(app.runForm, c).ref.trim();  // (the builds of each branch: [build] ref)
      if (was && !confirm(`The builds are of ${was} now (Build → Source): of each value of ${n} instead?`)) return;
      app.runForm.axes = [...(app.runForm.axes || []), {name: n, values: refs.slice(0, 2).join(', '), zip: ''}];
      app.runForm.build = {...app.runForm.build, [c]: {...buildOf(app.runForm, c), ref: `{${n}}`}};
      renderRunInnerKeep();
      const rows = document.querySelectorAll('[data-srow="axes"]'); if (rows.length) rows[rows.length - 1].querySelector('[data-r=values]').focus();
      return schedulePreview(100);
    }
    const sref = t.closest('[data-sref]');
    if (sref) return addRefValue(sref.dataset.sval, sref.dataset.sref);
    const add = t.closest('[data-sadd]');
    if (add) {
      app.runForm = readStudyForm(); app.runFormDirty = true;
      const k = add.dataset.sadd;
      app.runForm[k] = [...(app.runForm[k] || []), k === 'axes' ? {name: '', values: '', zip: '', about: ''} : k === 'computed' ? {name: '', expr: '', about: ''} : k === 'files' ? {name: '', text: '', fill: true, source: ''} : k === 'outputs' ? {name: '', path: '', about: '', keep: true} : k === 'never' ? {machine: '', when: '', why: ''} : {name: '', file: '', how: 'regex', regex: '', column: '', key: '', type: 'float', match: 'last'}];
      renderRunInnerKeep();
      const rows = document.querySelectorAll(`[data-srow="${k}"]`); if (rows.length) rows[rows.length - 1].querySelector(k === 'axes' || k === 'computed' ? '[data-r=name]' : 'input').focus();
      return;
    }
    const rm = t.closest('[data-srm]');
    if (rm) { app.runForm = readStudyForm(); app.runFormDirty = true; app.runForm[rm.dataset.srm].splice(+rm.dataset.i, 1); renderRunInnerKeep(); return schedulePreview(100); }
    const sv = t.closest('[data-ssave]');
    if (sv) return saveStudy(sv);
    if (t.closest('[data-srevert]')) {  // (no question: Undo, in the toast, brings the changes back)
      const snap = {sel: app.runSel, isNew: app.runNew, form: readStudyForm(), tab: app.runFormTab, restore: app.runRestore, restoreOf: app.runRestoreOf, n: formChanges().length};
      if (app.runNew) startNewStudy(); else await loadStudyForm();
      renderRunInnerKeep();
      schedulePreview(50);
      return toast(`Reverted ${snap.n || 'the'} change${snap.n === 1 ? '' : 's'}`, {kind: 'info', ms: 8000, action: {label: 'Undo', fn: () => {
        if (view !== 'run' || app.runSel !== snap.sel || app.runNew !== snap.isNew || !$('#study-form')) return;
        Object.assign(app, {runForm: snap.form, runFormDirty: true, runRestore: snap.restore, runRestoreOf: snap.restoreOf, runFormTab: snap.tab});
        renderRunInnerKeep(); schedulePreview(50);
      }}});
    }
    if (t.closest('[data-sdelete]')) {
      if (!confirm(`Delete the study ${studyTitle()}? Its directory goes, with the results and the outputs copied back (${app.runFormInfo.path || ''}). The runs' directories on the machines stay, and what Verify left there (verify/).`)) return;
      try { app.runDeleting = app.runSel; await stopPreview(); await runSettled(); await api(`/api/study/${encodeURIComponent(app.runSel)}/delete`, {}); app.runFormDirty = false; toast(`${studyTitle()} deleted`); go({view: 'runs'}, {push: false}); }
      catch (e) { toastError(e); }
      finally { app.runDeleting = null; }
      return;
    }
    if (t.closest('[data-runhist]')) { app.runHist = !app.runHist; if (app.runHistOf && app.runHistOf.err) app.runHistOf = null; return renderRun(); }  // (a run's history, open or closed: for all runs; one that failed asked again)
    const rc = t.closest('[data-rid]'), ln = t.closest('a[href]:not(.rclink)');
    if (rc && ln && rc.contains(ln)) return;  // (a link in a run's cell, to its build: it goes there, the run not opened)
    const ol = t.closest('[data-older]'), lf = t.closest('[data-lfold]'), ra = t.closest('[data-runsas]');
    if (lf) { const p = lf.dataset.lfold; if (!app.runFolded.delete(p)) app.runFolded.add(p); return renderRun(); }  // (a point's rows in the list, shown or folded)
    if (ra) return showRunsAs(ra.dataset.runsas);
    if (ol) { const k = ol.dataset.older; if (!app.runOlder.delete(k)) app.runOlder.add(k); return renderRun(); }  // (the older runs of a point, shown or hidden)
    if (rc && t.closest('a.rclink')) { if (!plainClick(ev)) return; ev.preventDefault(); }  // (another tab or window: the link's own)
    if (rc) {  // (its tab; by its badge 'N steps failed': its errors shown, open)
      const id = +rc.dataset.rid;
      return showRun(id, {from: {tab: app.runTab === 'run' ? null : app.runTab, run: app.runTab === 'run' ? app.runPick : null, sel: `#run-view ${app.runTab === 'run' ? '#run-detail ' : ''}.rc[data-rid="${id}"]`}, errs: t.closest('.stepsb') ? true : null});
    }
    const bw = t.closest('[data-brwhere]');
    if (bw) { const B = brState(); B.where = bw.dataset.brwhere; B.dir = ''; renderRun(); await brList(); return renderRun(); }
    const bd = t.closest('[data-brdir]');
    if (bd) {
      const B = brState(), had = document.activeElement === bd;
      B.dir = bd.dataset.brdir; if (B.deep && B.q.trim()) B.q = '';
      renderRun(); await brList(); renderRun();
      if (had && document.activeElement === document.body) ($('#br-table tr[tabindex]') || $('#run-view .brpath a:last-of-type'))?.focus({preventScroll: true});  // (opened by keyboard: on in it)
      return;
    }
    if (t.closest('[data-brref]')) { renderRun(); await brList(); return renderRun(); }
    const bo = t.closest('[data-bropen]');
    if (bo) {
      const B = brState(), k = brKey(B.where, bo.dataset.bropen), had = document.activeElement === bo;  // (had, by keyboard: the focus on its tab)
      if (isStd(bo.dataset.bropen) && stdKey(app.runLog, bo.dataset.bropen) === k) { app.runLogTab = bo.dataset.bropen; renderRun(); tabBack('logtab', had); await brLoadFile(k); return renderRun(); }  // (its own tab)
      if (!B.tabs.includes(k)) B.tabs.push(k); app.runLogTab = k; renderRun(); tabBack('logtab', had); await brLoadFile(k); return renderRun();
    }
    const bc = t.closest('[data-brclose]');
    if (bc) { const B = brState(), k = bc.dataset.brclose, had = document.activeElement === bc; B.tabs = B.tabs.filter(x => x !== k); delete B.files[k]; if (app.runLogTab === k) app.runLogTab = null; renderRun(); tabBack('logtab', had); if (!app.runLogTab) { await loadRunLog(); renderRun(); } return; }
    const bf = t.closest('[data-brfrom]'), bm = t.closest('[data-brmore]');
    const fk = (bf || bm) && shownKey();
    if (fk && app.runBr && app.runBr.files[fk]) { const f = app.runBr.files[fk]; await brLoadFile(fk, bf ? {start: bf.dataset.brfrom === 'start', bytes: 20000, at: null, hit: null} : {bytes: Math.min(f.bytes * 4, 4000000), hitThere: false}); return renderRun(); }
    const lt = t.closest('[data-logtab]');
    if (lt) {
      ev.preventDefault(); app.runLogTab = lt.dataset.logtab; renderRun();
      if (app.runLogTab === FILES_TAB && !brState().data) { await brList(); renderRun(); }
      else if (brOf(app.runLogTab) && !brState().files[app.runLogTab]) { await brLoadFile(app.runLogTab); renderRun(); }  // (job.sh: loaded once opened)
      else if (logFileQ(app.runLogTab) && app.runLog && app.runLog.file !== app.runLogTab) { await loadRunLog(); renderRun(); }
      return;
    }
    const b = t.closest('[data-run]');
    if (!b) return;
    if (b.dataset.run === 'clearsel') { ev.preventDefault(); app.runChosen.clear(); app.runPtLast = app.runCellLast = null; chosenKept(); return renderRun(); }  // (not Escape: only this)
    if (b.dataset.run === 'choosenewer' && app.runData && !app.runData.failed) {
      ev.preventDefault(); const d = app.runData;
      chooseShown(app.runChosen, ofBatch(d, batchShown(d)), resolveChosen(app.runChosen, d, ofBatch(d, batchShown(d))).newer); chosenKept(); return renderRun();
    }
    if (b.dataset.run === 'clearbuilds') { ev.preventDefault(); runBuildSel.clear(); return renderRun(); }
    if (b.dataset.run === 'clearon') { ev.preventDefault(); app.runOn = ''; renderRun(); const s = $('#run-view [data-onfilter]'); if (s) s.focus({preventScroll: true}); return; }
    if (!app.runData || app.runData.failed || app.runData.name !== app.runSel) return;  // (drawn for a study no longer the one chosen)
    const act = b.dataset.run, on = app.runOn ? [app.runOn] : null;
    if (BAR_ACTS.includes(act)) return bulkRun(act);  // (the bar's commands: of the chosen, else the study's)
    const one = ['again1', 'reset1', 'cancel1', 'count1'].includes(act) && (runById(app.runData, app.runPick) || null);
    const name1 = one ? `${tT(one.target)} · ${one.slug} · ${repSay(one)}` : '';
    if (act === 'run') {  // (Run…: what goes in, the shared data; of the chosen: exactly their cells)
      const d = app.runData, pre = cellsPre(d, 'run'), news = pre ? pre.cells : d.runs.filter(toRun);
      const c = await askRun(d, news.length ? 'fill' : 'more', buildsOf(d, r => !r.problem).filter(needsBuild).length, pre);
      if (!c || !(await verifyGate(c.on))) return;
      runBusy.add(act); renderRun();
      try {
        const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/submit`, {mode: c.mode, repin: c.repin, batch: c.batch, ...(c.cells ? {cells: c.cells} : {points: c.points, on: c.on})});
        queued(r);
      } catch (e) { toastError(e); }
      finally { runBusy.delete(act); await loadRun(true); }
      return;
    }
    if (act === 'again1' && !one) return;  // (not asked: nothing is overwritten)
    if (act === 'cancel1') {
      if (!one || !confirm(`Cancel the run ${name1}?`)) return;
      runBusy.add(act); renderRun();
      try { toast(`${(await api(`/api/study/${encodeURIComponent(app.runSel)}/cancel`, {ids: [one.run.id]})).cancelled} run cancelled`); }
      catch (e) { toastError(e); }
      finally { runBusy.delete(act); await loadRun(true); }
      return;
    }
    if (act === 'count1') {  // (it is to count, or not any more)
      if (!one || runBusy.has(act)) return;
      runBusy.add(act);  // (its button not disabled: the focus stays on it)
      try { await api(`/api/study/${encodeURIComponent(app.runSel)}/dont_count`, {runs: [[one.run.id, null]], off: !countOff(one)}); resultsAnew(); }
      catch (e) { toastError(e); }
      finally { runBusy.delete(act); await loadRun(true); }
      return;
    }
    if (act === 'reset1') return one && deleteRuns(act, [one], {what: `the run ${esc(name1)}`}, runBusy);
    if (act === 'never1' || act === 'nevercell') {  // (Never run…: a rule of its point, shown first)
      const r1 = act === 'never1' && runById(app.runData, app.runPick);
      if (act === 'never1' && !r1) return;
      if (await askNever(app.runData, r1 ? {run: r1.run.id} : {target: b.dataset.t, point: b.dataset.p})) await loadRun(true);
      return;
    }
    if (act === 'try') {
      const x = await askTry(app.runData, cellsPre(app.runData, 'try'));
      if (!x || !(await verifyGate(x.on))) return;
      runBusy.add(act); renderRun();
      try {
        const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/submit`, {mode: 'try', values: x.values, ...(x.cells ? {cells: x.cells} : {points: x.points, on: x.on})});
        queued(r);
      } catch (e) { toastError(e); }
      finally { runBusy.delete(act); await loadRun(true); }
      return;
    }
    if (act === 'again1' && !(await verifyGate([one.target]))) return;
    const repin = act === 'build' && app.runData && movedPins(app.runData).length ? await askBuildCommits(app.runData) : [];
    if (!repin) return;
    runBusy.add(act); renderRun();
    try {
      if (act === 'build') {
        const ticked = app.runData ? app.runData.builds.filter(b => runBuildSel.has(bselKey(b)) && bOn(b)).map(b => [b.target, b.variant, b.code]) : [];
        const of = ticked.length ? ticked : app.runChosen.size ? buildsOf(app.runData, r => !r.problem && runIn(r)).filter(needsBuild).map(b => [b.target, b.variant, b.code]) : null;  // (those the chosen need)
        const r = of && !of.length ? {builds: []} : await api(`/api/study/${encodeURIComponent(app.runSel)}/build`, of ? {repin, builds: of} : {repin, points: [], on});  // (none: not all)
        toast(r.builds.length ? `${r.builds.length} build${r.builds.length > 1 ? 's' : ''} started (of ${r.total})` : 'Nothing to build');
      } else if (act === 'again1') {
        const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/submit`, {mode: 'again', runs: [one.run.id]});
        queued(r);
      } else if (act === 'poll') await api(`/api/study/${encodeURIComponent(app.runSel)}/poll`, {});
    } catch (e) { toastError(e); }
    finally { runBusy.delete(act); await loadRun(true); }
  });
}
