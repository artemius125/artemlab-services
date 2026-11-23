/*
 * Apple System Management Control (SMC) Tool
 * Copyright (C) 2006 devnull
 * Portions Copyright (C) 2013 Michael Wilber
 *
 * This program is free software; you can redistribute it and/or
 * modify it under the terms of the GNU General Public License
 * as published by the Free Software Foundation; either version 2
 * of the License, or (at your option) any later version.

 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.

 * You should have received a copy of the GNU General Public License
 * along with this program; if not, write to the Free Software
 * Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA  02110-1301, USA.
 */

#ifndef ARTEMLAB_SMC_H
#define ARTEMLAB_SMC_H

#include <IOKit/IOKitLib.h>

typedef struct {
    char key[5];
    UInt32 dataSize;
    char dataType[5];
    unsigned char bytes[32];
} SMCVal_t;

void smc_init(void);
void smc_close(void);
kern_return_t SMCReadKey(const char *key, SMCVal_t *value);
kern_return_t SMCWriteKey(SMCVal_t value);

#endif
