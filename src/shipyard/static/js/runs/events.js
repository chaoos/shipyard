// The study view's handlers, kept whole: input, focus, change and click (the runs' actions and the form's)
import {app} from '../app.js';
import {formCheck} from '../form/check.js';
import {curUnit, errGo, formUnits, markScaling} from '../form/fields.js';
import {PROFILERS, autoPrograms, buildKey, insertIntoScript, insertPlaceholder, jobToggle, loadBuilds, lookPrograms, profCheck, saveStudy, sharedLoad} from '../form/jobs.js';
import {paintCounts} from '../form/marks.js';
import {callPreviewHtml, exampleFile, renameValue, runTry, scriptTemplate, startNewStudy, valueSlots} from '../form/model.js';
import {paintPhBad} from '../form/phcheck.js';
import {loadPreview, schedulePreview, showFormTab, sourcePreview, testScript, tryExtract, updatePreviewParts} from '../form/preview.js';
import {formChanges, formDirty, readStudyForm, updateFormTabs} from '../form/read.js';
import {addRefValue, usePatchLinesHtml, useWarnHtml} from '../form/summary.js';
import {mT, tT} from '../lib/names.js';
import {isTextEntry} from '../lib/paint.js';
import {toast, toastError} from '../lib/toast.js';
import {$, api} from '../lib/util.js';
import {cedPaint} from '../lib/widgets.js';
import {go, syncRoute, view} from '../nav.js';
import {plotDirty} from '../plot/data.js';
import {loadPlotData, rerenderPlot} from '../plot/tab.js';
import {askBuildCommits, askDeleteRuns, askDeleteTrials, askMoveRuns, askRun, askTry, movedPins, valuesText} from './dialogs.js';
import {RUN_FAILED} from './facts.js';
import {loadPost, loadPostPreview, postDirty, scheduleOutMatches, schedulePostPreview} from './post.js';
import {bOn, bselKey, loadRun, loadStudyForm, manyReps, needsBuild, repsDirty, repsNow, runBuildSel, runBusy, runIn, runKept, runMeta, runPoints, setTrial, studyTitle, trialReset} from './study.js';
import {FILES_TAB, brKey, brList, brListHtml, brLoadFile, brOf, brState, isStd, loadRunLog, logFileQ, renderRun, renderRunInnerKeep, runById, shownKey, stdKey} from './view.js';
import {loadVerify, verifyGate} from './verify.js';
// A change that draws the form anew (a value renamed …) waits for where the focus goes (Tab, a click): drawn then, the
// focus kept there, so what is typed next goes in; or after 0 ms, the focus going nowhere. Read from app.runForm
// meanwhile, which has the change (readStudyForm draws it first).
function deferRender() { clearTimeout(app.sfPending); app.sfPending = setTimeout(flushRender, 0); }
// Several job scripts (a code's builds that run alone, a run group): this one's shown
export function showScriptUnit(key) {
  app.runForm = readStudyForm(); app.sfScriptCode = key;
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
  document.addEventListener('focusin', () => { if (app.sfPending) flushRender({caretEnd: Date.now() - downAt < 300}); }, true);
}
// Another tab of the study (a click, Verify first): its changes not saved asked first (false: refused, it stays), then
// in the URL, its data loaded
export async function showRunTab(tab) {
  if (app.runTab === 'settings' && tab !== 'settings' && formDirty() && !confirm('Discard the changes you have not saved?')) return false;
  if (app.runTab === 'settings' && tab !== 'settings') { app.runFormFor = undefined; app.runFormDirty = false; }
  if (app.runTab === 'process' && tab !== 'process' && tab !== 'plot' && postDirty() && !confirm('Discard the post-processing you have not saved?')) return false;
  if (app.runTab === 'plot' && tab !== 'plot' && tab !== 'process' && plotDirty()) { if (!confirm('Discard the plots you have not saved?')) return false; app.runPlot.plots = JSON.parse(app.runPlot.orig); app.runPlot.pick = null; }
  app.runTab = tab; syncRoute();
  if (tab === 'settings' && app.runFormFor !== app.runSel) { renderRun(); await loadStudyForm(); }
  if (tab === 'process' && (!app.runPost || app.runPost.name !== app.runSel)) { renderRun(); await loadPost(); return true; }
  if (tab === 'plot') {
    const there = app.runPost && app.runPost.name === app.runSel && app.runPlot;
    if (!there) app.runPost = null;
    renderRun(); await (there ? loadPlotData() : loadPost());
    return true;
  }
  if (tab === 'runs' && app.runPick) { renderRun(); await loadRunLog(); }  // (the run opened there: as it is now)
  if (tab === 'verify') { renderRun(); await loadVerify(); return true; }
  renderRun();
  return true;
}
// The run detail closed (✕, Escape): the focus back on its cell
export function closeRun() {
  const id = app.runPick;
  app.runPick = null; app.runLog = null; app.runLogTab = null; app.runReveal = false; syncRoute(); renderRun();
  const td = $(`#run-view td[data-rid="${id}"]`), a = td && td.querySelector('a.rclink');
  if (a) a.focus({preventScroll: true});
  else if (td) { td.tabIndex = -1; td.focus({preventScroll: true}); }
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
    if (ev.target.dataset.s === 'build_target' || ev.target.dataset.btcode) {  // (other targets: other builds, their state)
      clearTimeout(app.runBuilds.timer); app.runBuilds.timer = setTimeout(() => { if ($('#study-form') && app.runFormTab === 'build') loadBuilds(); }, 700); }
    app.runFormDirty = true;  // (the head follows: updateFormTabs)
    paintCounts();
    const up = ev.target.closest('[data-upatches]');
    if (up) up.querySelector('summary').textContent = [...up.querySelectorAll('[data-upatch]:checked')].map(x => x.value).join(', ') || 'choose…';
    const mv = ev.target.closest('[data-mvals]');
    if (mv) mv.querySelector('summary').textContent = [...mv.querySelectorAll('[data-mv]:checked')].map(x => x.value).join(', ') || 'choose…';
    const cps = document.querySelectorAll('[data-callprev]'), uws = document.querySelectorAll('[data-usewarn]');
    if (cps.length || uws.length) {
      const ff = readStudyForm(), us = ff.uses.filter(u => u.as === 'script');
      cps.forEach((e, i) => { if (us[i]) e.innerHTML = callPreviewHtml(us[i], ff); });
      uws.forEach((e, i) => { if (ff.uses[i]) e.innerHTML = useWarnHtml(ff.uses[i]); });
    }
    const ff2 = document.querySelector('[data-upatchlines]') && readStudyForm();
    if (ff2) document.querySelectorAll('#study-form [data-srow="uses"]').forEach((r, i) => { const e = r.querySelector('[data-upatchlines]'); if (e && ff2.uses[i]) e.innerHTML = usePatchLinesHtml(ff2.uses[i]); });
    updateFormTabs();
    formCheck.kick(); schedulePreview();
  });
  $('#run-view').addEventListener('focusin', ev => {
    const t = ev.target;
    if (!t.isConnected) return;  // (the form drawn anew as the focus came: the field focused is the new one's)
    if (t.closest('#study-form') && !t.closest('#sf-ph') && (t.tagName === 'TEXTAREA' || (t.tagName === 'INPUT' && t.type === 'text'))) app.runLastField = t;
  });
  $('#run-view').addEventListener('mousedown', ev => { if (ev.target.closest('[data-ph]')) ev.preventDefault(); });  // (the field keeps its cursor)
  $('#run-view').addEventListener('change', ev => {
    const t = ev.target;
    if (t.matches('[data-resfilter]')) { app.runResTarget = t.value; return renderRun(); }
    if (t.matches('[data-runold]')) {  // (the outdated runs too, or not)
      app.runOld = t.checked;
      if (app.runTab === 'process') return loadPostPreview();
      return app.runTab === 'plot' ? rerenderPlot() : renderRun();
    }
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
    if (t.matches('[data-omrun], [data-shsel]')) return;  // (the Output tab's run looked at, shared directories ticked: not the form)
    if (t.id === 'sf-trysrc') { runTry.src = t.value; runTry.out = null; app.runForm = readStudyForm(); return renderRunInnerKeep(); }
    if (t.closest('#study-form') && !app.runForm) return;  // (a field left as the form loads anew: drawn again once loaded)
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
      if (t.matches('[data-s=code], [data-sl=codes], [data-sl^="variants:"], [data-tg], [data-s="scaling.kind"], [data-s="scaling.over"], [data-srow=axes] [data-r=name], [data-sl=variants], [data-srow=uses] select, [data-srow=extract] [data-r=how], [data-s="profile.tool"], [data-j="profile.tool"], [data-srow=outputs] input, [data-s="one_script"]')) {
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
    else if (t.id === 'run-kept') {  // (the trial now, or a kept trial: the tabs show it)
      if (t.value) runKept[app.runSel] = +t.value; else delete runKept[app.runSel];
      app.runPick = null; app.runLog = null; app.runLogTab = null; runPoints.clear();
      syncRoute();
      if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; app.runPost.rel = null; }
      if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; app.runPlot.pick = null; }
      loadRun(true).then(() => { if (app.runTab === 'process' && app.runPost && app.runPost.form) schedulePostPreview(0); if (app.runTab === 'plot') loadPlotData(); });
    }
  });
  document.addEventListener('click', ev => {  // (a dropdown of several values closes on a click outside it)
    document.querySelectorAll('details[data-mvals][open], details[data-upatches][open]').forEach(d => { if (!d.contains(ev.target)) d.open = false; });
  });
  $('#run-view').addEventListener('click', async ev => {
    const t = ev.target;
    const ps = t.closest('input[data-ptsel]');
    if (ps) {  // (a point chosen or not: its state as clicked; shift: the boxes from the last one clicked too)
      const on = ps.checked, boxes = [...ps.closest('table').querySelectorAll('input[data-ptsel]')], i = boxes.indexOf(ps);
      const from = ev.shiftKey && app.runPtLast != null ? boxes.map((x, j) => x.dataset.ptsel === app.runPtLast ? j : -1).filter(j => j >= 0).sort((a, b) => Math.abs(a - i) - Math.abs(b - i))[0] : undefined;
      for (const x of from === undefined ? [ps] : boxes.slice(Math.min(from, i), Math.max(from, i) + 1)) on ? runPoints.add(x.dataset.ptsel) : runPoints.delete(x.dataset.ptsel);
      app.runPtLast = ps.dataset.ptsel;
      return renderRun();
    }
    const pa = t.closest('input[data-ptsel-all]');
    if (pa) {  // (every point shown, or none)
      if (pa.checked) pa.closest('table').querySelectorAll('input[data-ptsel]').forEach(x => runPoints.add(x.dataset.ptsel));
      else runPoints.clear();
      app.runPtLast = null;
      return renderRun();
    }
    const tb = t.closest('[data-rtab]');
    if (tb) return showRunTab(tb.dataset.rtab);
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
    const sft = t.closest('[data-sftab]');
    if (sft && $('#study-form')) {
      showFormTab(sft.dataset.sftab);
      const fe = sft.dataset.sffield && $(`#study-form [data-s="${sft.dataset.sffield}"]`);
      const jb = fe && fe.closest('.jbody[hidden]'); if (jb) jobToggle(+jb.dataset.jbody, true);
      if (fe) { fe.scrollIntoView({block: 'center'}); fe.focus(); }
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
      app.runForm.uses = (app.runForm.uses || []).filter(u => u.as !== 'branch');
      app.runForm.axes = [...(app.runForm.axes || []), {name: n, values: refs.slice(0, 2).join(', '), zip: ''}];
      app.runForm.uses.push({value: n, as: 'branch', text: '', file: '', lang: 'shell'});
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
      const firstFree = () => { const ns = [...(app.runForm.axes || []).map(a => a.name.trim()).filter(Boolean)]; return ns.find(n => !(app.runForm.uses || []).some(u => u.value === n)) || ns[0] || ''; };
      app.runForm[k] = [...(app.runForm[k] || []), k === 'axes' ? {name: '', values: '', zip: '', about: ''} : k === 'computed' ? {name: '', expr: '', about: ''} : k === 'files' ? {name: '', text: '', fill: true, source: ''} : k === 'outputs' ? {name: '', path: '', about: '', keep: true}
        : k === 'uses' ? {value: firstFree(), as: 'flag', text: '', file: '', lang: 'shell'} : {name: '', file: '', how: 'regex', regex: '', column: '', key: '', type: 'float', match: 'last'}];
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
      if (!confirm(`Delete the study ${studyTitle()}? Its directory goes, with the results and the outputs copied back (${app.runFormInfo.path || ''}). The runs' directories on the machines stay.`)) return;
      try { await api(`/api/study/${encodeURIComponent(app.runSel)}/delete`, {}); app.runFormDirty = false; toast(`${studyTitle()} deleted`); go({view: 'runs'}, {push: false}); }
      catch (e) { toastError(e); }
      return;
    }
    const rmode = t.closest('[data-rmode]');
    if (rmode) {  // (trials or the real runs: the tabs show and act on them)
      const on = rmode.dataset.rmode === 'trial';
      if (on === !!(app.runData && app.runData.trial)) return;
      setTrial(on); trialReset(); syncRoute();
      renderRun();
      await loadRun(true);
      if (app.runTab === 'process' && app.runPost && app.runPost.form) schedulePostPreview(0);
      if (app.runTab === 'plot') loadPlotData();
      return;
    }
    const rc = t.closest('[data-rid]'), ln = t.closest('a[href]:not(.rclink)');
    if (rc && ln && rc.contains(ln)) return;  // (a link in a run's cell, to its build: it goes there, the run not opened)
    if (rc) { app.runPick = +rc.dataset.rid; app.runLog = null; app.runLogTab = null; app.runReveal = true; syncRoute({push: true}); renderRun(); await loadRunLog(); return renderRun(); }
    const bw = t.closest('[data-brwhere]');
    if (bw) { const B = brState(); B.where = bw.dataset.brwhere; B.dir = ''; renderRun(); await brList(); return renderRun(); }
    const bd = t.closest('[data-brdir]');
    if (bd) { const B = brState(); B.dir = bd.dataset.brdir; if (B.deep && B.q.trim()) B.q = ''; renderRun(); await brList(); return renderRun(); }
    if (t.closest('[data-brref]')) { renderRun(); await brList(); return renderRun(); }
    const bo = t.closest('[data-bropen]');
    if (bo) {
      const B = brState(), k = brKey(B.where, bo.dataset.bropen);
      if (isStd(bo.dataset.bropen) && stdKey(app.runLog, bo.dataset.bropen) === k) { app.runLogTab = bo.dataset.bropen; renderRun(); await brLoadFile(k); return renderRun(); }  // (its own tab)
      if (!B.tabs.includes(k)) B.tabs.push(k); app.runLogTab = k; renderRun(); await brLoadFile(k); return renderRun();
    }
    const bc = t.closest('[data-brclose]');
    if (bc) { const B = brState(), k = bc.dataset.brclose; B.tabs = B.tabs.filter(x => x !== k); delete B.files[k]; if (app.runLogTab === k) app.runLogTab = null; renderRun(); if (!app.runLogTab) { await loadRunLog(); renderRun(); } return; }
    const bf = t.closest('[data-brfrom]'), bm = t.closest('[data-brmore]');
    const fk = (bf || bm) && shownKey();
    if (fk && app.runBr && app.runBr.files[fk]) { const f = app.runBr.files[fk]; await brLoadFile(fk, bf ? {start: bf.dataset.brfrom === 'start', bytes: 20000} : {bytes: Math.min(f.bytes * 4, 4000000)}); return renderRun(); }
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
    if (b.dataset.run === 'clearpts') { ev.preventDefault(); runPoints.clear(); app.runPtLast = null; return renderRun(); }
    if (b.dataset.run === 'clearbuilds') { ev.preventDefault(); runBuildSel.clear(); return renderRun(); }
    if (!app.runData || app.runData.failed || app.runData.name !== app.runSel) return;  // (drawn for a study no longer the one chosen)
    const act = b.dataset.run, points = [...runPoints], on = app.runOn ? [app.runOn] : null, onText = app.runOn ? ` on ${tT(app.runOn)}` : '';
    if (act === 'closelog') return closeRun();
    const trial = !!(app.runData && app.runData.trial), tw = trial ? 'trial ' : '';
    if (act === 'cancel' && !confirm(`Cancel the ${tw}runs under way${points.length ? ' of the chosen points' : ''}${onText} of ${studyTitle()}?`)) return;
    const one = ['again1', 'reset1', 'cancel1', 'move1'].includes(act) && (runById(app.runData, app.runPick) || null);
    if (app.runData && app.runData.kept && ['again', 'again1'].includes(act)) {  // (a kept trial's runs: tried again in the trial now)
      const d = app.runData, k = d.kept, ki = d.kept_info || {};
      const runs = act === 'again1' ? (one && one.run ? [one] : []) : d.runs.filter(r => r.run && (r.run.state === 'completed' || RUN_FAILED.includes(r.run.state)) && runIn(r));
      if (!runs.length) return;
      const reps = Math.max(ki.repeats || d.trial_repeats || 1, ...runs.map(r => r.rep)), warm = Math.min(ki.warmup ?? d.trial_warmup ?? 0, reps - 1);
      const what = runs.length === 1 ? `${tT(runs[0].target)} · ${runs[0].slug}${reps > 1 ? ' · rep ' + runs[0].rep : ''}` : `the ${runs.length} runs${points.length ? ' of the chosen points' : ''}${onText}`;
      const anew = d.trial_runs && JSON.stringify(ki.values || null) !== JSON.stringify(d.trial_values || null);
      if (!confirm(`Try again ${what} of kept trial ${k} as trial runs of the trial now? They run with the study as it is now (${reps} repeat${reps > 1 ? 's' : ''}${warm ? `, ${warm} warm-up` : ''}${ki.values ? `, only ${valuesText(ki.values)}` : ''}, as kept trial ${k}). Kept trial ${k} stays as it is; ${anew ? `the trial now (of other values) is kept first and begun anew` : 'the trial now is kept first if they replace runs of it'}.`)) return;
      runBusy.add(act); renderRun();
      try {
        const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/submit`, {mode: 'try', trial: {repeats: reps, warmup: warm, values: ki.values || null}, runs: runs.map(x => ({target: x.target, slug: x.slug, rep: x.rep})), on: [...new Set(runs.map(x => x.target))]});
        toast(`${r.runs} trial run(s) queued in the trial now${r.builds.length ? `, ${r.builds.length} build job(s)` : ''}${r.skipped ? `, ${r.skipped} skipped (problems)` : ''}`);
        delete runKept[app.runSel]; app.runPick = null; app.runLog = null; app.runLogTab = null; syncRoute();
        if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; } if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; }
      } catch (e) { toastError(e); }
      finally { runBusy.delete(act); await loadRun(true); }
      return;
    }
    if (act === 'again' && trial && !confirm(`Try again the ${b.textContent.replace(/\D/g, '')} finished trial runs${points.length ? ' of the chosen points' : ''}${onText}? Each new one replaces the old one.`)) return;
    if (act === 'run') {  // (the real runs: Run…: what goes in, the trials, the shared data)
      const d = app.runData, news = d.runs.filter(r => !r.run && !r.problem);
      const needed = new Set(d.runs.filter(r => r.instance && !r.problem).map(r => (r.code || '') + '\u0000' + r.target + '\u0000' + r.instance));
      const c = await askRun(d, news.length ? 'fill' : 'more', d.builds.filter(x => needed.has(buildKey(x))).filter(needsBuild).length);
      if (!c || !(await verifyGate(c.on))) return;
      runBusy.add(act); renderRun();
      try {
        const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/submit`, {mode: c.mode, repin: c.repin, points: c.points, on: c.on, batch: c.batch});
        toast(`${r.runs} run(s) queued${r.builds.length ? `, ${r.builds.length} build job(s)` : ''}${r.skipped ? `, ${r.skipped} skipped (problems)` : ''}`);
      } catch (e) { toastError(e); }
      finally { runBusy.delete(act); await loadRun(true); }
      return;
    }
    if (act === 'again1' && (!one || !confirm(trial ? `Try ${tT(one.target)} · ${one.slug}${manyReps(app.runData) ? ' · rep ' + one.rep : ''} again? The new run replaces its data: the files copied back and its values in the results.`
      : `Run ${tT(one.target)} · ${one.slug}${manyReps(app.runData) ? ' · rep ' + one.rep : ''} once more? A new run of it (of its points the study has), the next repeat of its point; this one stays as it ran.`))) return;
    if (act === 'cancel1') {
      if (!one || !confirm(`Cancel the ${tw}run ${tT(one.target)} · ${one.slug}${manyReps(app.runData) ? ' · rep ' + one.rep : ''}?`)) return;
      runBusy.add(act); renderRun();
      try { toast(`${(await api(`/api/study/${encodeURIComponent(app.runSel)}/cancel`, {ids: [one.run.id], trial})).cancelled} ${tw}run cancelled`); }
      catch (e) { toastError(e); }
      finally { runBusy.delete(act); await loadRun(true); }
      return;
    }
    if (act === 'reset1' && !trial) {  // (a real run; a trial run's: Delete trial data, below)
      if (!one || !confirm(`Delete the run ${tT(one.target)} · ${one.slug}${manyReps(app.runData) ? ' · rep ' + one.rep : ''}? It cannot be undone. Deleted: its directory on ${mT(one.target.split('%')[0])} (${one.run.run_dir || 'none'}), its files copied back, its row in the results and its state (log, values). The shared directory stays.`)) return;
      runBusy.add(act); renderRun();
      try {
        const r = await api(`/api/run/${one.run.id}/reset`, {});
        toast(r.error ? `Deleted, but ${r.error}` : `${tT(one.target)} · ${one.slug}: deleted`, r.error ? 10000 : 3000);
        app.runPick = null; app.runLog = null; app.runLogTab = null; syncRoute();
        if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; }
        if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; }
      } catch (e) { toastError(e); }
      finally { runBusy.delete(act); await loadRun(true); }
      return;
    }
    if (act === 'try') {
      const x = await askTry(app.runData);
      if (!x || !(await verifyGate(x.on))) return;
      runBusy.add(act); renderRun();
      try {
        const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/submit`, {mode: 'try', trial: {repeats: x.repeats, warmup: x.warmup, values: x.values}, points: x.points, on: x.on, ...(x.runs ? {runs: x.runs} : {})});
        toast(`${r.runs} trial run(s) queued${r.builds.length ? `, ${r.builds.length} build job(s)` : ''}${r.skipped ? `, ${r.skipped} skipped (problems)` : ''}`);
      } catch (e) { toastError(e); }
      finally { runBusy.delete(act); await loadRun(true); }
      return;
    }
    if (act === 'move' || act === 'move1') {  // (trial runs real runs, or real runs trial runs)
      const toReal = trial, what = toReal ? 'real' : 'trial';
      let ids;
      if (act === 'move1') {
        if (!one || !one.run) return;
        if (!confirm(`Make ${tT(one.target)} · ${one.slug}${manyReps(app.runData) ? ' · rep ' + one.rep : ''} ${toReal ? `a real run? The next repeat of its point in the real runs, in the results; ${app.runData.kept ? 'its files copied back move along (its directory on the machine is the trial\'s now)' : 'its directory on the machine and its files copied back move along'}.` : 'a trial run of the trial now? Out of the results, the first repeat of its point free in the trial; its directory on the machine and its files copied back move along.'}`)) return;
        ids = [one.run.id];
      } else {
        ids = await askMoveRuns(app.runData);
        if (!ids || !ids.length) return;
      }
      runBusy.add(act); renderRun();
      try {
        const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/move`, {ids, to: what});
        const n = r.moved.length;
        toast(`${n ? `${n === 1 && act === 'move1' ? `${tT(one.target)} · ${one.slug}: now ${what} run, rep ${r.moved[0].rep}` : `${n} run${n > 1 ? 's' : ''} made ${what} runs`}` : 'Nothing moved'}${r.errors.length ? `; ${r.errors.join('; ')}` : ''}`, r.errors.length ? 12000 : 4000);
        if (r.moved.some(x => x.id === app.runPick)) { app.runPick = null; app.runLog = null; app.runLogTab = null; syncRoute(); }
        if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; }
        if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; }
      } catch (e) { toastError(e); }
      finally { runBusy.delete(act); await loadRun(true); }
      return;
    }
    if (act === 'delruns') {
      const ids = await askDeleteRuns(app.runData);
      if (!ids || !ids.length || !confirm(`Delete ${ids.length} run${ids.length > 1 ? 's' : ''} of ${studyTitle()}? It cannot be undone.`)) return;
      runBusy.add(act); renderRun();
      try {
        const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/runs`, {delete: ids}), bad = (r.machines || []).filter(m => m.error);
        toast(`${r.deleted} run${r.deleted !== 1 ? 's' : ''} deleted${bad.length ? `; ${bad.map(m => `${tT(m.machine)}: ${m.error}`).join('; ')}` : ''}`, bad.length ? 10000 : 3000);
        if (ids.includes(app.runPick)) { app.runPick = null; app.runLog = null; app.runLogTab = null; syncRoute(); }
        if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; }
        if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; }
      } catch (e) { toastError(e); }
      finally { runBusy.delete(act); await loadRun(true); }
      return;
    }
    if (act === 'deltrials' || act === 'reset1' && trial) {  // (a run's Delete trial data: the same, that run first)
      if (act === 'reset1' && !one) return;
      const which = await askDeleteTrials(app.runData, act === 'reset1' ? one : null);
      if (!which || !which.length) return;
      runBusy.add(act); renderRun();
      try {
        const whole = which.filter(w => w !== 'run'), msgs = [];
        if (which.includes('run')) {
          const r = await api(`/api/run/${one.run.id}/reset`, {});
          msgs.push(`${tT(one.target)} · ${one.slug}${app.runData.kept ? ` (from kept trial ${app.runData.kept})` : ''}${r.error ? ` (but ${r.error})` : ''}`);
        }
        const r = whole.length ? await api(`/api/study/${encodeURIComponent(app.runSel)}/trials`, {delete: whole}) : null;
        const bad = r && whole.includes('trial') ? r.machines.filter(m => m.error) : [];
        if (runKept[app.runSel] && whole.includes(`kept:${runKept[app.runSel]}`)) delete runKept[app.runSel];
        msgs.push(...whole.map(w => w === 'trial' ? 'the trial now' : w.replace(':', ' ')));
        toast(bad.length ? `Trial data deleted, but not on ${bad.map(m => `${tT(m.machine)} (${m.error})`).join(', ')}: Delete trial data again later` : `Deleted: ${msgs.join(', ')}`, bad.length ? 10000 : 3000);
        app.runPick = null; app.runLog = null; app.runLogTab = null; syncRoute();
        if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; }
        if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; }
      } catch (e) { toastError(e); }
      finally { runBusy.delete(act); await loadRun(true); }
      return;
    }
    if ((act === 'again' || act === 'again1') && !(await verifyGate(act === 'again1' ? [one.target] : on))) return;
    const repin = act === 'build' && app.runData && movedPins(app.runData).length ? await askBuildCommits(app.runData) : [];
    if (!repin) return;
    runBusy.add(act); renderRun();
    try {
      if (act === 'build') {
        const chosen = app.runData ? app.runData.builds.filter(b => runBuildSel.has(bselKey(b)) && bOn(b)).map(b => [b.target, b.variant, b.code]) : [];
        const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/build`, chosen.length ? {repin, builds: chosen} : {repin, points, on});
        toast(r.builds.length ? `${r.builds.length} build${r.builds.length > 1 ? 's' : ''} started (of ${r.total}): tab Builds` : 'Nothing to build');
        app.runTab = 'builds'; syncRoute();
      } else if (act === 'again' || act === 'again1') {
        const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/submit`, {...(act === 'again1' ? {mode: 'again', runs: [{target: one.target, slug: one.slug, rep: one.rep}]} : {mode: act, points, on}), ...(trial ? {trial: true} : {})});
        toast(`${r.runs} ${tw}run(s) queued${r.builds.length ? `, ${r.builds.length} build job(s)` : ''}${r.skipped ? `, ${r.skipped} skipped (problems)` : ''}`);
      } else if (act === 'cancel') {
        toast(`${(await api(`/api/study/${encodeURIComponent(app.runSel)}/cancel`, {points, on, trial})).cancelled} ${tw}run(s) cancelled`);
      } else if (act === 'poll') await api(`/api/study/${encodeURIComponent(app.runSel)}/poll`, {});
    } catch (e) { toastError(e); }
    finally { runBusy.delete(act); await loadRun(true); }
  });
}
