// Imported from Yish1/UniXNU-meizu21 (311391e) board/components/MeizuGpuClockCheck.h.
// Meizu21 board component, kept byte-identical except for this banner and
// 'static int' -> 'static inline int' (a header must not warn as an unused static).
/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * Meizu SM8650 retained clock checks, shared by live GMU health checks.
 * GCC HWCG bit1 is not an OFF indication. GPUCC actual state follows
 * original Meizu ClockDxe HAL IsOn: upper nibble 0 or 2.
 */
#ifndef MEIZU_GPU_CLOCK_CHECK_H
#define MEIZU_GPU_CLOCK_CHECK_H
#include <stdint.h>
static inline int meizu_gpu_clock_gate(unsigned i,uint32_t value){
 if(value==0xffffffffu)return 0;
 switch(i){
 case 0:return (value&0x80000001u)==1; /* CFG: ignore HWCG bit1 */
 case 1:return (value&((value&2u)?1u:0x80000001u))==1; /* MEMNOC */
 case 2:return (value&1u)==1; /* SNOC DVM BRANCH_HALT_DELAY */
 case 3:case 6:return (value&0xd0000000u)==0; /* GPUCC SMMU/AHB */
 case 4:return (value&1u)==0; /* CX collapse released */
 case 5:return (value&0x80000000u)!=0; /* CX power on */
 default:return 0;
 }
}
#endif
