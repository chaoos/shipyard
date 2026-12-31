// The page's state that more than one of its parts sets: app.X (a module cannot assign another's variable; a property, yes)
export const app = {
  actFilter: {study: '', machine: '', code: '', who: ''},  // (Activity's log: of one study, machine or code, by whom; its route's)

  // --- builds
  sel: null, tab: 'log', shownBuild: null, cellData: null, popFor: null,
  cellKept: new Map(),  // (the last answers of the cells seen last, by cellKey: shown at once on coming back, builds/detail.js loadCell)
  buildWait: null,  // (a build opened by its id alone, #/build/ID, its cell being looked up: nav.js applyBuilds)
  logPane: null,  // logPane: the part chosen (null: the current one)
  ansiState: {},  // The state carries over lines and chunks of the same log (ansiState, reset with the log).
  tsDays: {},  // (and the last day of its timestamps, by part: lib/logline.js fmtLog)
  staleShown: [],  // (the stale cells the matrix shows: what its 'Update stale shown' takes)
  // What to bring into sight once the opened cell's detail is drawn (builds/detail.js applyReveal): {key, block, cell}, key
  // the cellKey of the cell it was asked for, block the detail's ('start', 'nearest'), cell: the matrix's box to it too
  reveal: null,
  recentLimit: 50,  // (the last builds asked for: Recent's 'older builds' more)

  // --- configuration
  cfgSel: null, cfgTab: 'form', cfgDirty: false, cfgShown: null, cfgOut: '',
  cfgPage: null, cleanFilter: null,  // (Clean up or Settings shown in the configuration, cfgSel null: 'cleanup'; its ?machine=, config/cleanup.js; or 'settings', config/settings.js)
  cfgEditTab: 'form',  // (a machine's Test tab: the tab whose form or TOML is edited, drawn hidden beside it, config/editor.js cfgEditing)
  cfgOrig: '',  // (the machine's or code's form or TOML as shown: cfgChanged compares with it)
  cfgPanelOrig: new Map(),  // (each step's values as shown: its tab's mark, config/steps.js)
  cfgRestore: null,  // (a version loaded into the TOML tab, not saved: {key KIND/NAME, n, raw})
  // The changes not saved of the other tab, carried over (config/editor.js cfgSwitchTab): {key KIND/NAME, from 'form'
  // (raw: the TOML the form gives) or 'toml' (form: the form the TOML gives), renames (of the form: the builds go
  // along), restore, restore_of (a version restored before)}; on the tab they were carried to only
  cfgCarry: null,
  cfgKeep: null,  // (a Save's editor, drawn anew next: what is typed in it since stays, config/keep.js; key: KIND/NAME/TAB it is drawn as)
  cfgStep: '',
  cfgBase: null,  // (the machine's or code's base as shown: Save sends it, a 409 when it changed since)
  cmdData: null,
  cmdPicked: false,  // (the build of 'Values of' and Commands chosen by hand: it no longer follows the block being edited, until another code)
  cfgDraftRes: null,  // (the draft check's last answer, of the form or TOML: config/draft.js)
  cfgDraftSteps: new Map(),  // (the steps with what that answer says fails or Save refuses: their '!', step → its first message)
  cfgFocus: null,  // (the list's item just opened, {a, keys: by keyboard}: the focus to its editor's heading once drawn, nav.js focusPicked)
  cfgPrefill: null,  // (a new machine's first fields, from the first run's Add this computer: {title, focus}, config/editor.js)
  envSeq: 0,  // (an environment's build block and its run block share an id: data-envid)
  titles: {machines: {}, codes: {}},  // (the names shown of machines and codes, by id: lib/names.js)

  // --- run: studies
  runSel: null, runData: null,  // (runData: its plan; null while it is not in, {failed} when it could not be)
  runHead: null,  // (what is known of it without its plan: /api/study/ID/head, then the last plan; runs/parts.js headNow)
  runKept: new Map(),  // (the last plans of the studies seen last, by study: runs/parts.js keepPlan)
  runTab: 'overview',  // (a fixed tab, or 'run': the run tab of runPick)
  runPick: null, runLog: null, runLogTab: null,  // (the run whose tab is shown; its output, the tab of it shown: as runBr, runLogWait, runLogErr, runErrShow, runErrs of the run shown)
  runOpen: [], runOpenOf: new Map(),  // (the run tabs open, in their order; of each study, as left: runs/runtabs.js)
  runTabs: new Map(),  // (each run tab's own state, by run, while the page lives: its output, files, errors, scroll; where it was opened from)
  runClosed: new Set(),  // (the run tabs closed: Back does not open them again)
  runMore: false,  // (the menu of the run tabs that do not fit: open)
  tabScroll: {},  // (where a fixed tab of the study was scrolled to when left: Runs there again)
  runHist: false, runHistOf: null,  // (a run's history shown, for all runs; the last loaded: {id, key, events, err, busy}, runs/timeline.js)
  runBr: null,  // (the picked run's files, browsed: brState)
  runLogWait: null, runLogErr: null,  // (its output asked of its machine, waited for: {pick, on, since}; what that said, the output as last seen kept: {pick, e})
  runNew: false,
  formCheckRes: null, formCheckSent: null,  // (the study form's draft check: its last answer, and what it was of: form/check.js)
  runReveal: false,  // (the run tab opened, by a click or a link: its detail brought into sight and focused once drawn with its output)
  runQ: '',  // (the studies' filter, as typed: kept for the tab's session, runs/view.js wireRunList)
  runListReveal: true,  // (the study chosen into the list's sight when it is drawn next: the first time, another chosen)
  runIdWait: null,  // (a run opened by its id alone, #/run/ID: its study asked for meanwhile, nav.js)
  runShown: null,  // (what the study was last drawn from: a poll's redraws only when it changed; null: drawn anew)
  runWorking: {},  // (what of the study is being worked out anew, the last known shown meanwhile: {plan, results, verify, list: as of when (0: none known)}; runs/study.js worked)
  runBatch: null,  // (the Try or Run whose runs alone the Runs tab shows, ?batch=; null: all)
  runFetchAsk: null,  // (Activity's Fetch…: {study, ids, at}, its dialog opened once the study's plan is in; runs/fetch.js fetchAsked)
  batchNote: null,  // (its note being typed, not saved yet: {study, id, was (its note as it is), text, busy})
  ptData: null,  // (a study of data points: its points view, {name, data} or {name, failed}; points/grid.js)
  ptWhere: {},  // (its conditions chosen: {a value's name: [the values shown, each JSON.stringify]})
  ptChosen: new Set(),  // (the repeats chosen on it: points/choose.js)
  ptLast: null,  // (the one clicked last there: {row, target, rep}, Shift's anchor)
  ptRange: null,  // (a phone's Select range, on: {from: the first one tapped, as ptLast; null: not yet}; points/grid.js)
  ptOpen: [],  // (the data points' tabs open, in their order: 'TARGET/SLUG'; points/ptab.js)
  ptPick: null,  // (the one shown, tab 'point')
  ptTabs: new Map(),  // (each one's own: {data, failed, att: the attempt shown in it}; of the study shown)
  ptOpenOf: new Map(),  // (those open of each study, as they were left)
  ptClosed: new Set(),  // (those closed: Back does not open them again)
  jobsData: null,  // (the tab Jobs: {name, data} or {name, failed}; points/jobs.js)
  jobsOpen: new Map(),  // (its Runs folded or unfolded by the user: id -> open)
  jobOpen: new Set(),  // (the jobs opened, their tabs below them)
  jobPane: new Map(),  // (each one's tab, kept once it is closed: id -> 'attempts' (none said), 'history', 'job.sh', 'stdout', 'stderr')
  jobFocus: null,  // (the job gone to from an attempt's view or a notification, marked: {study, collect, job, att})
  jobAsk: null,  // (the job or Run to bring into sight: points/jobs.js askJob)
  led: null,  // (the last address the page was led to by the browser: {hash, at}; push.js)
  jobFiles: new Map(),  // (a job's own file shown in its tab: id -> {which, data, err, busy, wait})
  ptFocus: null,  // (the square the keyboard is on, its key: points/grid.js)
  ptAsk: null,  // (what Needs attention asked of Data points: {study, attempts, collect, states, act}; points/cmdbar.js ptAsked)
  ptAtts: new Map(),  // (each attempt looked at: {data, failed, pane, where, dir, ls, files}; points/attempt.js)
  runOn: '',  // (the target the actions are limited to, e.g. a machine added later; '': all)
  runOlder: new Set(),  // (the cells of the runs' table whose older runs are shown: 'MACHINE POINT'; runs/cell.js)
  runChosen: new Map(),  // (the cells and runs chosen on Runs, by their ticks: runs/chosen.js; per study in sessionStorage)
  runFolded: new Set(),  // (the points of Runs' list whose rows are folded: their slugs)
  runPtLast: null, runCellLast: null,  // (the point whose row's box was clicked last, the cell ([target, point]): a shift-click chooses from it)
  runReps: null,  // (as ticked, not saved yet; null: as saved)
  dataOf: {},  // (which runs Results, Post-process and Plot take, by study: a selection's text or the name of a saved one; none: the current ones. runs/data.js)
  runRes: null,  // (the results of that choice, other than the current ones: {name, data, out, failed}; runs/data.js loadResults)
  resView: null,  // (how the Results tab is looked at: {of: the study, q, f, sort, dir, size, page}; runs/results.js)
  runHistOpen: null,  // (a study whose Settings → History opens when its form is loaded)
  runPost: null,  // {name, form: {extract, derive, combine}, orig, outputs, out, busy, run, file, timer, seq, error}
  runPlot: null,  // {name, plots, orig, out, busy, seq, pick: {i, k, li, pi}, cache: [the data of each plot (plotAll)]}
  runVerify: null,  // (the tab Verify) {name, data: {units, ok} (as lib/load.js: null loading, {failed}), busy: Set of 'all' or 'TARGET\0INSTANCE\0CODE', seq}
  lastHash: null,  // (location.hash, set once the page has read it)
  histN: 0, undoing: false,  // (the history entry shown: its state.n; going back to it after a change refused: nav.js)

  // --- the form of a study
  runForm: null, runFormFor: undefined, runFormInfo: {}, runFormDirty: false, runFormErr: null,  // (the study's form)
  runDeleting: null,  // (the study being deleted: no preview of it asked meanwhile, form/preview.js loadPreview)
  runFormSeq: 0,  // (one more with each form loaded or begun: what is shown of an earlier one is drawn anew, runs/view.js renderRunAround)
  runConflict: null,  // (the study changed since its form was loaded: what the banner says, Load it or Save mine anyway)
  runFormTab: 'where', runFormOrig: null,  // (the form's tab shown; the form as last saved)
  sfLit: null,  // (the Summary's row of a value just gone to: {name, until}; drawn anew meanwhile, lit still)
  runLoc: '',
  runRestore: null, runRestoreOf: null,  // (a version loaded into the form or the TOML, not saved: its number; of a removed study: its history's key)
  runPrev: null, runPrevPick: null, runPrevTab: 'script', runTest: null,
  ptTable: null,  // (the points' table of What varies as one looks at it, of the study open: {of, q, sort, dir, size, page, bad}; form/ptable.js)
  runLastField: null,  // (where a click on a placeholder writes it)
  sfPending: null,  // (a change's drawing of the form, waiting for where the focus goes: runs/events.js)
  runSrc: {busy: false, out: null, sent: null},
  runProgs: {busy: false, out: null},  // (the programs of the build, on its machine: for the job script)
  runPatch: {busy: false, files: null, key: null, err: null, find: '', open: null, browse: false, dirs: new Set(), tree: null},  // (tab Patch: the source's files, the file being edited)
  runBuilds: {busy: false, out: null, sent: null, timer: null},  // (the builds the form's runs need: tab Build)
  runProf: {},  // (the profiler check of each job script: 0 the first, k the k-th of [[job]])
  jobOpen: {},  // (with several job scripts: k open (true); not set: closed. The only one: always open)
  jobPickOpen: null,  // (the job script whose machine list is open)
  sfScriptCode: null,  // (several job scripts: whose the tab Job script shows; the field says whose it holds: data-unit)
};
