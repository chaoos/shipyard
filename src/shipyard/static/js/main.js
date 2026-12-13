// The page: its parts wired up (listeners, observers, the DOM) in the order the one script had them, then started
import {wireActions} from './builds/actions.js';
import {wireDiagFlags, wireTargetFields} from './builds/detail.js';
import {wireFilter, wireMatrix} from './builds/matrix.js';
import {wireBuildSys} from './config/buildsys.js';
import {wireCommands} from './config/commands.js';
import {wireConfigEditor} from './config/editor.js';
import {wireExplain} from './config/explain.js';
import {wireLayers} from './config/layers.js';
import {loadConfig} from './config/list.js';
import {wireSteps} from './config/steps.js';
import {wirePatch} from './form/patch.js';
import {wireJobView, wireRanges} from './form/preview.js';
import {wireMatchFields} from './form/read.js';
import {wireHistory, wireOutdatedBadges} from './history.js';
import {onRetry, wireRetry} from './lib/load.js';
import {wireLogOptions} from './lib/log.js';
import {wirePaint} from './lib/paint.js';
import {wireHeader} from './lib/reveal.js';
import {wireCopy, wireMdPreview} from './lib/util.js';
import {wireCombo, wireEditors} from './lib/widgets.js';
import {startLive, wireLive} from './live.js';
import {startNav, view, wireNavIcons} from './nav.js';
import {wirePlot} from './plot/tab.js';
import {wireFormFocus, wireRunView} from './runs/events.js';
import {wirePost} from './runs/post.js';
import {loadRun, wireStudy} from './runs/study.js';
import {wireRunList} from './runs/view.js';
import {wireVerify} from './runs/verify.js';
wireHeader();  // (--hdr: the header's height, kept)
wireOutdatedBadges();
wireLogOptions();
wireNavIcons();
wireMatrix();
wireMdPreview();
wireFilter();
wireDiagFlags();
wireCombo();
wirePaint();
wireFormFocus();
wireTargetFields();
wireActions();
wireEditors();
wireExplain();
wireCommands();
wireBuildSys();
wireLayers();
wireSteps();
wireConfigEditor();
wireStudy();
wireHistory();
wirePost();
wirePlot();
wireCopy();
wireMatchFields();
wireJobView();
wirePatch();
wireRanges();
wireRunList();
wireVerify();
wireRunView();
wireRetry();  // ([data-retry]: a view's load again, as registered here)
onRetry('studies', () => loadRun(true));
onRetry('config', () => loadConfig());

startNav();  // fromHash(); app.lastHash = location.hash; popstate, hashchange; links to routes
if (view === 'config') loadConfig();
if (view === 'run') loadRun(true);

wireLive();  // visibilitychange
startLive();  // refreshSoon(); listen(); the 2.5 s poll
document.documentElement.dataset.ready = '';  // (the page is up: #boot hidden, tests wait for it)
