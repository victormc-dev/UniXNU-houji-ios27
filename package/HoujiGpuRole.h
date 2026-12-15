/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * The GPU role the A740 user client reads, declared for the archive that is compiled before the kernel.
 *
 * scripts/build-houji-gpu-headers.py writes PRIO_DARWIN_GPU_BACKGROUND/UTILITY into bsd/sys/resource_private.h
 * of the xnu work tree before the archives build, and task_get_gpu_role() is declared here and defined in
 * HoujiGpuRole.c, force-included by build-adreno740-kits.py. There is no role assignment on this port, so the
 * function returns 0 and every client takes the priority the render server set for the foreground.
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

#ifdef __cplusplus
extern "C" {
#endif
int task_get_gpu_role(task_t task);
#ifdef __cplusplus
}
#endif
