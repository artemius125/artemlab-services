#pragma once
// A publication is a service. Legacy transports are private implementation
// details.
#import "service_names.h"
#import <Foundation/Foundation.h>
static BOOL ALPublicationAutomatic(NSDictionary *profile, NSString *route) {
  if ([route length] &&
      [[profile objectForKey:@"removedRoutes"] containsObject:route])
    return NO;
  NSNumber *value = [route length] ? [[profile objectForKey:@"routeAutomatic"]
                                         objectForKey:route]
                                   : nil;
  if (value)
    return [value boolValue];
  value = [profile objectForKey:@"autoResume"];
  BOOL legacy = [profile objectForKey:@"adapter"] != nil;
  return (value ? [value boolValue] : legacy) &&
         (![route length] ||
          ![[profile objectForKey:@"disabledRoutes"] containsObject:route]);
}
static NSArray *ALPublications(NSArray *connections) {
  NSMutableArray *rows = [NSMutableArray array];
  for (NSDictionary *p in connections) {
    if (![[p objectForKey:@"hasToken"] boolValue] &&
        ![p objectForKey:@"adapter"])
      continue;
    BOOL paired = [[p objectForKey:@"adapter"] isEqual:@"personal-apps"];
    NSArray *routes =
        paired
            ? [NSArray arrayWithObjects:@"1a084e3a-3220-4e57-a617-08bc793a3cfd",
                                        @"c3a3beee-1c80-4907-a729-72ff858d54da",
                                        nil]
            : [NSArray arrayWithObject:@""];
    for (NSString *route in routes) {
      if ([[p objectForKey:@"removedRoutes"] containsObject:route])
        continue;
      NSMutableDictionary *row = [[p mutableCopy] autorelease];
      NSString *pid = [p objectForKey:@"id"];
      [row setObject:pid forKey:@"connectionID"];
      [row setObject:[route length] ? route : pid forKey:@"publicationID"];
      if (paired) {
        BOOL journal = [route hasPrefix:@"1a084"];
        [row setObject:route forKey:@"route"];
        [row setObject:journal ? @"Бортовой журнал" : @"Task Tracker"
                forKey:@"name"];
        [row setObject:[NSNumber numberWithInt:journal ? 8787 : 8788]
                forKey:@"port"];
        [row setObject:journal ? @"home.artemlab.voice-journal"
                               : @"home.artemlab.task-tracker"
                forKey:@"serviceLabel"];
        [row setObject:
                 journal
                     ? @"https://serenely-prospering-planthopper.cloudpub.ru/"
                     : @"https://impolitely-believable-accentor.cloudpub.ru/"
                forKey:@"url"];
        [row
            setObject:[NSNumber numberWithBool:ALPublicationAutomatic(p, route)]
               forKey:@"autoResume"];
      } else if ([[p objectForKey:@"adapter"] isEqual:@"repovault"]) {
        [row setObject:@"RepoVault" forKey:@"name"];
        [row setObject:@"home.artemlab.repovault" forKey:@"serviceLabel"];
        [row setObject:@"https://stunningly-emulated-kestrel.cloudpub.ru/"
                forKey:@"url"];
      }
      [row setObject:ALServiceName([row objectForKey:@"serviceLabel"],
                                   [row objectForKey:@"name"])
              forKey:@"name"];
      [rows addObject:row];
    }
  }
  return rows;
}
