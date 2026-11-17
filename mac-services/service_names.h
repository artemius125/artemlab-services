#pragma once
// One user-owned display name per stable launchd identity; no runtime changes.
#import <Foundation/Foundation.h>
#include <sys/stat.h>
#ifndef ARTEMLAB_SERVICE_NAMES_PATH
#define ARTEMLAB_SERVICE_NAMES_PATH                                            \
  [NSHomeDirectory()                                                           \
      stringByAppendingPathComponent:@"Servers/Tools/Service-names.plist"]
#endif
static NSString *ALServiceNamesPath() { return ARTEMLAB_SERVICE_NAMES_PATH; }
static NSString *ALServiceName(NSString *label, NSString *fallback) {
  if (![label length])
    return fallback ?: @"Служба";
  NSString *name = [[NSDictionary
      dictionaryWithContentsOfFile:ALServiceNamesPath()] objectForKey:label];
  if ([name isKindOfClass:[NSString class]] && [name length])
    return name;
  NSDictionary *defaults = [NSDictionary
      dictionaryWithObjectsAndKeys:@"Бортовой журнал",
                                   @"home.artemlab.voice-journal",
                                   @"Task Tracker",
                                   @"home.artemlab.task-tracker", @"RepoVault",
                                   @"home.artemlab.repovault",
                                   @"Охлаждение Mac mini",
                                   @"home.artemlab.cooling", @"Защита SSH",
                                   @"home.artemlab.fail2ban",
                                   @"Резервное копирование",
                                   @"home.artemlab.personal-apps-backup", nil];
  name = [defaults objectForKey:label];
  if (name)
    return name;
  NSDictionary *job = [NSDictionary
      dictionaryWithContentsOfFile:
          [[@"/Library/LaunchDaemons" stringByAppendingPathComponent:label]
              stringByAppendingPathExtension:@"plist"]];
  return [job objectForKey:@"Comment"] ?: fallback ?: label;
}
