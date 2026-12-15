/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * The board stubs the Adreno 750 archives cannot get from anywhere else.
 *
 * task_get_gpu_role() is not among them: xnu-12377 defines it (osfmk/kern/task.c), and the earlier copy here
 * collided with that declaration at compile time (CI 49471765450).
 */
#include <kern/task.h>
#include <vm/vm_page.h>

/* The user mappings of a physical page, which Adreno740 asks for when it frees an owned buffer object:
 * it counts how many of the object's first pages a task still maps and records the last one. This port
 * publishes no user mapping of GPU memory, so the answer is zero mappings, and the driver takes its
 * unmapped path. Adreno740 declares the symbol weak_import, but a kernel link resolves it statically,
 * so it has to exist. xnu-12377's own pmap.o also defines it, so this copy is weak: the kernel's wins
 * when present, and this zero answer closes the link otherwise (CI 49544801322 hit a duplicate). */
__attribute__((weak)) unsigned int
native_pmap_user_mappings(ppnum_t pn, void **pmap, uint64_t *va, char *name)
{
	(void)pn;
	(void)pmap;
	(void)va;
	(void)name;
	return 0;
}

/* The pool size the GPU driver reports for its own diagnostics. Adreno740 defines it when its memory
 * pool is built; this board's probe reads it from the power path before that, so a weak zero lets the
 * link close and the diagnostic row read 0 instead of a pool size. */
__attribute__((weak)) unsigned int native_adreno_pool_mib = 0;
