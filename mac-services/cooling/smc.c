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

#include "smc.h"
#include <stdio.h>
#include <string.h>

enum {
    SMC_SELECTOR = 2,
    SMC_READ_BYTES = 5,
    SMC_WRITE_BYTES = 6,
    SMC_READ_KEY_INFO = 9,
    KEY_CACHE_CAPACITY = 100
};

typedef struct {
    char major, minor, build, reserved;
    UInt16 release;
} SMCVersion;

typedef struct {
    UInt16 version, length;
    UInt32 cpuPLimit, gpuPLimit, memPLimit;
} SMCPowerLimits;

typedef struct {
    UInt32 dataSize, dataType;
    char dataAttributes;
} SMCKeyInfo;

/* Preserve the AppleSMC user-client structure layout on the wire. */
typedef struct {
    UInt32 key;
    SMCVersion version;
    SMCPowerLimits powerLimits;
    SMCKeyInfo keyInfo;
    char result, status, command;
    UInt32 data32;
    unsigned char bytes[32];
} SMCRequest;

static io_connect_t connection;
static struct {
    UInt32 key;
    SMCKeyInfo info;
} key_cache[KEY_CACHE_CAPACITY];
static size_t cached_keys;

void smc_init(void) {
    io_service_t device = IOServiceGetMatchingService(kIOMasterPortDefault, IOServiceMatching("AppleSMC"));
    if (!device) {
        fprintf(stderr, "No AppleSMC service found.\n");
        return;
    }
    kern_return_t result = IOServiceOpen(device, mach_task_self(), 0, &connection);
    IOObjectRelease(device);
    if (result != kIOReturnSuccess)
        fprintf(stderr, "AppleSMC open failed (0x%08x).\n", (unsigned int)result);
}

void smc_close(void) {
    if (connection) {
        IOServiceClose(connection);
        connection = 0;
    }
    cached_keys = 0;
}

static UInt32 encode_key(const char *key) {
    return ((UInt32)(unsigned char)key[0] << 24) |
           ((UInt32)(unsigned char)key[1] << 16) |
           ((UInt32)(unsigned char)key[2] << 8) |
           (UInt32)(unsigned char)key[3];
}

static kern_return_t call_smc(const SMCRequest *input, SMCRequest *output) {
    if (!connection)
        return kIOReturnNotOpen;
    size_t output_size = sizeof(*output);
    return IOConnectCallStructMethod(connection, SMC_SELECTOR, input, sizeof(*input),
                                     output, &output_size);
}

/* The controller accesses SMC serially and caches metadata between polls. */
static kern_return_t key_info(UInt32 key, SMCKeyInfo *info) {
    size_t i;
    for (i = 0; i < cached_keys; ++i) {
        if (key_cache[i].key == key) {
            *info = key_cache[i].info;
            return kIOReturnSuccess;
        }
    }

    SMCRequest input, output;
    memset(&input, 0, sizeof(input));
    memset(&output, 0, sizeof(output));
    input.key = key;
    input.command = SMC_READ_KEY_INFO;
    kern_return_t result = call_smc(&input, &output);
    if (result == kIOReturnSuccess) {
        *info = output.keyInfo;
        if (cached_keys < KEY_CACHE_CAPACITY) {
            key_cache[cached_keys].key = key;
            key_cache[cached_keys++].info = *info;
        }
    }
    return result;
}

kern_return_t SMCReadKey(const char *key, SMCVal_t *value) {
    SMCRequest input, output;
    memset(&input, 0, sizeof(input));
    memset(&output, 0, sizeof(output));
    SMCKeyInfo info;
    memset(value, 0, sizeof(*value));
    memcpy(value->key, key, 4);
    input.key = encode_key(key);
    kern_return_t result = key_info(input.key, &info);
    if (result != kIOReturnSuccess)
        return result;

    value->dataSize = info.dataSize;
    value->dataType[0] = (char)(info.dataType >> 24);
    value->dataType[1] = (char)(info.dataType >> 16);
    value->dataType[2] = (char)(info.dataType >> 8);
    value->dataType[3] = (char)info.dataType;
    input.keyInfo.dataSize = info.dataSize;
    input.command = SMC_READ_BYTES;
    result = call_smc(&input, &output);
    if (result == kIOReturnSuccess)
        memcpy(value->bytes, output.bytes, sizeof(value->bytes));
    return result;
}

kern_return_t SMCWriteKey(SMCVal_t value) {
    SMCVal_t current;
    kern_return_t result = SMCReadKey(value.key, &current);
    if (result != kIOReturnSuccess)
        return result;
    if (current.dataSize != value.dataSize || value.dataSize > sizeof(value.bytes))
        return kIOReturnError;

    SMCRequest input, output;
    memset(&input, 0, sizeof(input));
    memset(&output, 0, sizeof(output));
    input.key = encode_key(value.key);
    input.command = SMC_WRITE_BYTES;
    input.keyInfo.dataSize = value.dataSize;
    memcpy(input.bytes, value.bytes, sizeof(value.bytes));
    return call_smc(&input, &output);
}
