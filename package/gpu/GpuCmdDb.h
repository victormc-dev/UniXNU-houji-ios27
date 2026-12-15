// Imported from Yish1/UniXNU-meizu21 (311391e) board/components/MeizuGpuCmdDb.h.
// Meizu21 board component, kept byte-identical except for this banner and
// 'static int' -> 'static inline int' (a header must not warn as an unused static).
/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * Independent reader for Qualcomm's command database wire format.
 * Format reference: upstream drivers/soc/qcom/cmd-db.c; ARC encoding:
 * drivers/gpu/drm/msm/adreno/a6xx_gmu.c. No MMIO writes in this module.
 */
#ifndef MEIZU_GPU_CMD_DB_H
#define MEIZU_GPU_CMD_DB_H
#include <stdint.h>
#include <stddef.h>
struct MeizuArcResource {uint32_t address;unsigned count;uint16_t levels[32];};
static inline unsigned mzdb16(const unsigned char *p){return p[0]|((unsigned)p[1]<<8);}
static inline uint32_t mzdb32(const unsigned char *p){return mzdb16(p)|((uint32_t)mzdb16(p+2)<<16);}
struct MeizuCmdResource {uint32_t address;unsigned bytes,version;const unsigned char *data;};
/* Entries use padded eight-byte IDs, and offsets relative to byte 144. */
static inline int meizuCmdFind(const void *memory,size_t bytes,const char *name,unsigned slave,struct MeizuCmdResource *out){
 const unsigned char *b=(const unsigned char*)memory;
 if(!b || !name || !out || bytes<144 || mzdb32(b+4)!=0x0c0330db)return 0;
 unsigned n=0;while(n<8 && name[n])n++;if(!n || n==8)return 0;
 for(unsigned h=0;h<8;h++){
  const unsigned char *r=b+8+h*16;
  if(mzdb16(r)!=slave)continue;
  size_t start=144+mzdb16(r+2),data=144+mzdb16(r+4);unsigned count=mzdb16(r+6);
  if(start>bytes || count>(bytes-start)/24)return 0;
  for(unsigned i=0;i<count;i++){
   const unsigned char *e=b+start+i*24;unsigned j=0;
   for(;j<8;j++)if(e[j]!=(j<n?(unsigned char)name[j]:0))break;
   if(j!=8)continue;
   unsigned len=mzdb16(e+20);size_t at=data+mzdb16(e+22);uint32_t address=mzdb32(e+16);
   if(((address>>16)&15)!=slave || !len || at>bytes || len>bytes-at)return 0;
   out->address=address;out->bytes=len;out->version=mzdb16(r+8);out->data=b+at;return 1;
  }
 }
 return 0;
}
static inline int meizuArcResource(const void *memory,size_t bytes,const char *name,struct MeizuArcResource *out){
 struct MeizuCmdResource r;
 if(!out || !meizuCmdFind(memory,bytes,name,3,&r) || r.bytes%2 || r.bytes>sizeof(out->levels))return 0;
 out->address=r.address;out->count=r.bytes/2;
 for(unsigned i=0;i<out->count;i++)out->levels[i]=(uint16_t)mzdb16(r.data+i*2);
 return 1;
}
struct MeizuBcmResource {uint32_t address,unit;unsigned width,vcd;};
static inline int meizuBcmResource(const void *memory,size_t bytes,const char *name,struct MeizuBcmResource *out){
 struct MeizuCmdResource r;
 if(!out || !meizuCmdFind(memory,bytes,name,5,&r) || r.bytes!=8 || r.data[7])return 0;
 out->address=r.address;out->unit=mzdb32(r.data);out->width=mzdb16(r.data+4);out->vcd=r.data[6];return 1;
}
static inline int meizuArcVote(const struct MeizuArcResource *primary,const struct MeizuArcResource *mx,unsigned level,uint32_t *vote){
 if(!primary || !mx || !vote || !primary->count || primary->count>32 || !mx->count || mx->count>32)return 0;
 unsigned p=0,s=0,last=0;
 for(;p<primary->count;p++)if(primary->levels[p]>=level)break;
 if(p==primary->count)return 0;
 for(unsigned i=0;i<mx->count;i++)if(mx->levels[i])last=i;
 for(;s<mx->count;s++)if(mx->levels[s]>=primary->levels[p])break;
 if(s==mx->count)s=last;
 *vote=((uint32_t)primary->levels[p]<<16)|(s<<8)|p;return 1;
}
#endif
