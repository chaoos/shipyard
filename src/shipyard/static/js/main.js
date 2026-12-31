// The page: its parts wired up (listeners, observers, the DOM) in the order the one script had them, then started
import {wireActivity} from './activity.js';
import {app} from './app.js';
import {wireAttention} from './attention.js';
import {closeCell, wireActions} from './builds/actions.js';
import {pollLog, wireDiagFlags, wireTargetFields} from './builds/detail.js';
import {wireFilter, wireMatrix} from './builds/matrix.js';
import {openFilter, wirePhoneMatrix} from './builds/phone.js';
import {wireBuildSys} from './config/buildsys.js';
import {wireCleanup} from './config/cleanup.js';
import {closeCmd, wireCommands} from './config/commands.js';
import {wireConfigEditor} from './config/editor.js';
import {wireExplain} from './config/explain.js';
import {wireLayers} from './config/layers.js';
import {loadConfig} from './config/list.js';
import {settingsOpen, wireSettings} from './config/settings.js';
import {wireSteps} from './config/steps.js';
import {wireBuild} from './form/build.js';
import {wireHad} from './form/had.js';
import {wireFormKeys} from './form/jobs.js';
import {wirePatch} from './form/patch.js';
import {wirePhMarks} from './form/phcheck.js';
import {wireJobView, wireRanges} from './form/preview.js';
import {wirePoints} from './form/ptable.js';
import {wireMatchFields} from './form/read.js';
import {wireStepForm} from './form/steps.js';
import {wireCards} from './lib/cards.js';
import {wireHm} from './lib/hm.js';
import {wireHomeApp} from './homeapp.js';
import {wireHold} from './lib/hold.js';
import {wireHistory, wireOutdatedBadges} from './history.js';
import {focusBack, headOf, inEditor, shortcut, typing, wireActKeys, wireKeys, wireShortcuts} from './lib/keys.js';
import {openList, wireListLines} from './lib/listline.js';
import {onRetry, wireRetry} from './lib/load.js';
import {wireLogOptions} from './lib/log.js';
import {wirePaint} from './lib/paint.js';
import {wireViewport} from './lib/phone.js';
import {wireHeader} from './lib/reveal.js';
import {wireStrips} from './lib/strips.js';
import {$, wireCopy} from './lib/util.js';
import {wireCombo, wireDrops, wireEditors, wireHelpFold, wireMdFields} from './lib/widgets.js';
import {refresh, startLive, wireLive} from './live.js';
import {startNav, view, wireNavIcons, wireTheme} from './nav.js';
import {wireNotify} from './notify.js';
import {wirePhones} from './phones.js';
import {wirePlot} from './plot/tab.js';
import {wirePull} from './pull.js';
import {wirePush} from './push.js';
import {wireStudyCopy} from './runs/copy.js';
import {wireStudyConvert} from './runs/convert.js';
import {loadDataTab, wireData} from './runs/data.js';
import {wireFormFocus, wireRunView} from './runs/events.js';
import {wireFetch} from './runs/fetch.js';
import {wireRunsFit} from './runs/matrix.js';
import {wirePointBar} from './points/cmdbar.js';
import {wirePointTabs} from './points/ptab.js';
import {wireJobs} from './points/jobs.js';
import {wirePointsOverview} from './points/overview.js';
import {wirePointGrid} from './points/grid.js';
import {wirePost} from './runs/post.js';
import {wireResults} from './runs/results.js';
import {loadRun, wireStudy} from './runs/study.js';
import {wireRunList} from './runs/view.js';
import {loadVerify, wireVerify} from './runs/verify.js';
wireHold();  // (by touch: what a title says, a finger held on it; before every other listener)
wireViewport();  // (a phone's: not zoomed out)
wireHeader();  // (--hdr: the header's height, kept)
wireCards();  // (a phone's tables, a card per row: each value's column, their roles)
wireStrips();  // (a phone's menu and tabs, a line each: the one shown in sight)
wireListLines();  // (a phone's lists, folded to a line once one of them is shown)
wireOutdatedBadges();
wireLogOptions();
wireNavIcons();
wireTheme();
wireHomeApp();  // (opened by its icon: an app's window)
wirePush();  // (its notifications, by its worker)
wirePhones();  // (Open on a phone: a QR code)
wirePull();  // (pulled down: loaded again; from an iPhone's Home Screen only)
wireActivity();  // (the start page; the numbers beside Builds and Runs show its Under way now)
wireAttention();  // (its Needs attention)
wireNotify();  // (its head: desktop notifications)
wireMatrix();
wirePhoneMatrix();  // (a phone's matrix: the sheets of its cells and names, Filter, ⋯)
wireMdFields();
wireFilter();
wireDiagFlags();
wireCombo();
wireActKeys();  // (Enter and space on what is clicked but no button; after the combo box: an open list keeps its keys)
wireShortcuts();  // (after the combo box: an open list keeps its keys)
wireKeys();  // (the arrows in tabs, lists and the matrix)
shortcut('/', () => view === 'builds' && !typing(), () => { openFilter(); $('#mq').focus(); $('#mq').select(); });
shortcut('/', () => view === 'run' && !typing(), () => { openList($('#run-list')); $('#run-q').focus(); });
shortcut('Mod+s', () => view === 'config' && app.cfgTab !== 'history' && !!$('#cfg-editor .editor [data-cfg=save]'),
  () => $('#cfg-editor .editor [data-cfg=save]').click());  // (as a click: busy, its errors in sight)
wireFormKeys();  // (Mod+s: the study form's Save, the TOML's, Post-process's, Plot's)
// Escape: the topmost panel closed (not in a code editor: Escape then Tab leaves it), the focus back where it came from
shortcut('Escape', () => view === 'config' && !inEditor() && !!$('#cmdpanel'), () => closeCmd());
wireRunsFit();  // (the matrix's bands as the pane is wide)
wirePointGrid();  // (the grid of data points: its bands, its filter, choosing)
wirePointBar();  // (its command bar, Run…)
wirePointTabs();  // (a data point's tab, an attempt's view)
wireJobs();  // (the tab Jobs)
wirePointsOverview();  // (the Overview's counts that choose)
shortcut('Escape', () => view === 'builds' && !inEditor() && !!app.sel, () => { if (!closeCell()) $('#mq').focus({preventScroll: true}); });
// (on the heading of what an item of a list opened: back on the item)
for (const [v, pane, list] of [['run', 'run-view', '#run-list'], ['config', 'cfg-editor', '#cfg-list']])
  shortcut('Escape', () => view === v && !!document.activeElement && document.activeElement === headOf($('#' + pane)), () => focusBack(pane, `${list} a.item.on`));
wirePaint();
wireFormFocus();
wireTargetFields();
wireActions();
wireEditors();
wireHelpFold();  // (long help: what is open, kept)
wirePhMarks();  // (the job script's editor: its placeholders no run has marked)
wireExplain();
wireCommands();
wireBuildSys();
wireLayers();
wireSteps();
wireConfigEditor();
wireCleanup();  // (Configuration: Clean up)
wireSettings();  // (Configuration: Settings)
wireStudy();
wireHistory();
wireResults();  // (the tab Results: its search, filters, pages)
wirePost();
wirePlot();
wireCopy();
wireMatchFields();
wireStepForm();
wireHm();  // (a time limit's hours and minutes: lib/hm.js)
wireJobView();
wirePatch();
wireBuild();
wireRanges();
wirePoints();
wireHad();
wireRunList();
wireVerify();
wireRunView();
wireStudyCopy();  // (Copy…: the study's header, its Settings)
wireStudyConvert();  // (Convert…: the header of a study of runs)
wireData();
wireDrops();  // (dropdowns of boxes: the Data selector's, a plot's series)
wireFetch();
wireRetry();  // ([data-retry]: a view's load again, as registered here)
onRetry('studies', () => loadRun(true));
onRetry('verify', () => loadVerify());
onRetry('results', () => loadDataTab());
onRetry('config', () => loadConfig());
onRetry('settings', () => settingsOpen());
onRetry('refresh', () => refresh());  // (the connection's banner: Retry now)
onRetry('buildlog', () => pollLog(true));

startNav();  // fromHash(); app.lastHash = location.hash; popstate, hashchange; links to routes
if (view === 'config') loadConfig();
if (view === 'run') loadRun('open');

wireLive();  // visibilitychange
startLive();  // refreshSoon(); listen(); the 2.5 s poll
document.documentElement.dataset.ready = '';  // (the page is up: #boot hidden, tests wait for it)
