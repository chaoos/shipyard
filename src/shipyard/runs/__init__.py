"""Running studies: their builds, snapshots, job arrays, the minimal monitoring of their jobs, outputs and results."""

from __future__ import annotations

from .helpers import (UNDER_WAY, RUN_FILES_SHOWN, SLURM_STATES, POLL_RUNNING, POLL_PENDING, LOST_AFTER, run_limited,
                      PROGRAM_RE, dir_kb, cells_of, view_of, one_build_of, unit_label, code_of, program_paths,
                      sacct_ids, sacct_time, waiting_arrays, FP_PARTS, run_norm, run_fp, files_fp, own_files,
                      run_texts, udiff, recipe_lines, on_target, run_layer_name)
from .catalog import Catalog
from .preview import Previews
from .resolve import Resolving
from .outdated import Outdated
from .states import States
from .accept import Accepting
from .assume import Assuming
from .batches import Batches
from .plan import Planning
from .submit import Submitting
from .arrays import Arrays
from .collect import Collecting
from .fetch import Fetching
from .select import Selecting
from .post import PostProcessing
from .manage import Managing
from .browse import Browsing
from .verify import Verifying
from .history import RunHistory
from .steps import Steps
from .never import Never
from .copying import Copying
from .repeats import Repeats
from .topoints import ToPoints
from .pack import Packing
from .ptpreview import PointPreviews
from .jobsubmit import JobSubmitting
from .follow import JobFollowing
from .attcopy import AttemptCopying
from .curate import Curating
from .clean import Cleaning
from .pointsview import PointsView
from .attview import AttemptView
from .jobsview import JobsView
from .attsel import AttemptSelecting
from .attchanges import AttemptChanges
from .steptimes import StepTimes
from .storage import Storing


class Runs(Catalog, Previews, Resolving, Outdated, States, Accepting, Assuming, Batches, Planning, Submitting, Arrays, Collecting, Fetching, Selecting, PostProcessing, Managing, Browsing, Verifying, RunHistory, Steps, Never, Copying, Repeats, ToPoints, Packing, JobSubmitting, JobFollowing, AttemptCopying, Curating, Cleaning, PointsView, AttemptView, JobsView, AttemptSelecting, PointPreviews, AttemptChanges, StepTimes, Storing):
  """Yard: studies."""
