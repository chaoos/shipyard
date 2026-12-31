"""Studies: their definition (study.toml, and optional Python hooks), the runs it makes, and the scripts that run them.

A study is a directory with a study.toml, registered in the configuration (studies = [globs]). Nothing here touches the
database or the machines: shipyard.runs does, with what this module works out."""

from __future__ import annotations

from ..config import SCHEDULERS, TARGET_NAME, Config, as_lines, run_table
from ..names import variant_dir
from ..capture import MANIFEST as CAPTURES, capture_problem
from ..params import instance_name, split_instance, value_text
from .keys import (STUDY_KEYS, JOB_KEYS, OUTPUT_KEYS, STD_FILES, EXTRACT_KEYS, EXTRACT_FILES, BIG_FILE, EXTRACT_HOW,
                   COMBINE, REF_RE, BUILD_KEYS, MARKER_KEYS, SCRIPT_KEYS, BUILD_ORDER, PROFILERS, PROFILE_KEYS, PROFILE_RUNS,
                   PER_RANK, profile_command, ENV_NAME, NAME_RE, TRIAL, split_key, kept_of, BUILD_NAME, STUDY_PH,
                   EXPR_IN, ANY_PH, EXPR_NAME, SCALING_KINDS, RUN_SCRIPT, SHARED_SCOPES, ENV_FILE, OWNER_FILE, RESERVED_FILES,
                   OWN_OPTIONS, SHORT_OPTIONS, ALWAYS_COLLECT, ENV_TOKEN, ENV_PH, CODE_ENV_PH, BUILD_PH, SLOT_ENV_PH,
                   ONE_BUILD_PH, FINAL, FAILED, SUBMIT_FAILED, study_files)
from .values import (time_hours, zip_groups, parts_of, number, size_value, GRID_RE, grid_parts, counts_of,
                     time_hours_or_none, UNIT_PREFIX, UNIT_BASE, unit_scale, unit_factor, show_unit, column_keys,
                     set_columns, col_of, column_units, split_names, units_text, SPLIT_COL, list_text, RANGE_RE,
                     RANGE_MAX, range_values, has_range, axis_values, values_text, parse_list,
                     alias_size, own_point, point_values, row_points)
from .exprs import (DERIVE_FUNCS, GRID_FULL, GRID_LIT, REDUCE_FUNCS, PART_FUNCS, CALC_FUNCS, UnknownName, Unmet, grid_text,
                    as_grid, calc_names, Calc, grid_lits, calc, is_calc, check_calc, computed_order, expr_value, check_derive, derive_values, row_env)
from .when import When, WhenError, when_env, run_res
from .patches import source_path, PATCH_PH, patch_lines, patch_names, fill_patch, patch_file, study_sources
from .selection import CURRENT, is_spec, parse_selection, selection_text, clean as clean_selection
from .plots import (PLOT_SCALES, PLOT_NUMS, PLOT_CHOICES, PLOT_TEXT, PLOT_NAMES, PLOT_FLAGS, PLOT_PANEL, PLOT_KEYS, LINE_STYLES,
                    MARKER_STYLES, FUNC_KEYS, PLOT_FUNCS, SHOW_REPEATS, plot_expr, plot_names, check_plots, plot_form,
                    plots_from_form)
from .script import (BLOCK_FOR, BLOCK_END, OWN_NAME, outside_blocks_of, script_blocks, block_names, SKIP_LINE, drop_skipped,
                     ph_names, script_header_end, sbatch_options, sbatch_templates, option_values, merge_options,
                     resources_of, run_layers, group_layers, group_run, option_key, rename_ph, merge_run, run_dir_name, own_options, ph_tokens, job_script, uenv_start, uenv_run, uenv_of, env_file,
                     task_file, shell_runner, set_lines)
from .envs import (multi_inst, split_multi, build_slots, build_id, env_token, block_lines, codes_env_problem,
                   env_levels, LAUNCH_PH, other_code_problem, env_problem, env_block, put_env, unit_script)
from .extract import (check_extract, check_path, run_path, shell_path, check_outputs, file_pattern, check_columns, glob_re, path_matches,
                      _LISTINGS, listing_cache, run_listing, dirs_stamp, run_files, pick_files, extract_metrics, point_metrics,
                      collect_globs, point_dir_of, point_rows, regex_group, csv_columns, csv_cells, where_text,
                      WHERE_TOKEN, WHERE_CMP, WHERE_NODES, cell_value, csv_where, csv_rows_where, extract_from)
from .by import by_names, by_rows, by_text, check_by_names, csv_facts, is_by, metrics_text, pins_dropped, plots_fixed, plots_freed
from .results import (run_name, run_selected, is_warm, summary_csv, results_csv, RUN_COLUMNS, ATTEMPT_COLUMNS, write_if_changed, SIGNALS, WHY_RES,
                      log_order, log_files, log_reason)
from .errors import run_errors, failure_reason, exit_how
from .form import (STUDY_ORDER, SCRIPT_FILE, study_to_form, outputs_from_form, extract_from_form, study_from_form,
                   derive_from_form, profile_form, profile_from_form, runs_dropped, jobs_from_form, study_toml, when_field, never_field, step_field, post_into)
from .build import empty_build
from .old import RUNTIME_USES, COMPILE_USES, USE_KEYS, USE_DEFAULT_TEXT, convert
from .never import NEVER_KEYS, NEVER_WHY, never_rows, never_when, never_when_of
from .model import Study
