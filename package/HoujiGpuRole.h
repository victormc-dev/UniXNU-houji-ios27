/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * The GPU-adjacent board symbols the Adreno 750 archives need, declared for the archives that compile before the
 * kernel.
 *
 * task_get_gpu_role() is NOT declared here: xnu-12377 already ships it (osfmk/kern/task.h declares
 * `extern darwin_gpu_role_t task_get_gpu_role(task_t)`, osfmk/kern/task.c implements it), so a second declaration or
 * definition from this board is a conflict -- CI 49471765450 failed to compile the archive with "conflicting types for
 * 'task_get_gpu_role'" and "call to 'task_get_gpu_role' is ambiguous". The kernel's own answer is used, which is what
 * the reference boards get from the same source tree.
 *
 * What remains here: the two PRIO_DARWIN_GPU_* constants (scripts/build-houji-gpu-headers.py writes them into the work
 * tree when the feed lacks them; these fallbacks cover the compile-time ordering) and the declarations of the board
 * stubs in HoujiGpuRole.c.
 */
#pragma once
#include <kern/task.h>
#include <sys/resource_private.h>

#ifndef PRIO_DARWIN_GPU_BACKGROUND
#define PRIO_DARWIN_GPU_BACKGROUND 8
#endif
#ifndef PRIO_DARWIN_GPU_UTILITY
#define PRIO_DARWIN_GPU_UTILITY 9
#endif
