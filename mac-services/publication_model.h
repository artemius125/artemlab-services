// A publication is a service. Legacy transports are private implementation details.
#import <Cocoa/Cocoa.h>
#import "service_names.h"
static NSArray*ALPublications(NSArray*connections){
 NSMutableArray*rows=[NSMutableArray array];
 for(NSDictionary*p in connections){
  if(![[p objectForKey:@"hasToken"]boolValue]&&![p objectForKey:@"adapter"])continue;
  BOOL paired=[[p objectForKey:@"adapter"]isEqual:@"personal-apps"];
  NSArray*routes=paired?[NSArray arrayWithObjects:@"1a084e3a-3220-4e57-a617-08bc793a3cfd",@"c3a3beee-1c80-4907-a729-72ff858d54da",nil]:[NSArray arrayWithObject:@""];
  for(NSString*route in routes){if([[p objectForKey:@"removedRoutes"]containsObject:route])continue;NSMutableDictionary*row=[[p mutableCopy]autorelease];NSString*pid=[p objectForKey:@"id"];[row setObject:pid forKey:@"connectionID"];[row setObject:[route length]?route:pid forKey:@"publicationID"];
   if(paired){BOOL journal=[route hasPrefix:@"1a084"];[row setObject:route forKey:@"route"];[row setObject:journal?@"Бортовой журнал":@"Task Tracker"forKey:@"name"];[row setObject:[NSNumber numberWithInt:journal?8787:8788]forKey:@"port"];[row setObject:journal?@"home.artemlab.voice-journal":@"home.artemlab.task-tracker"forKey:@"serviceLabel"];[row setObject:journal?@"https://serenely-prospering-planthopper.cloudpub.ru/":@"https://impolitely-believable-accentor.cloudpub.ru/"forKey:@"url"];
    NSNumber*automatic=[[p objectForKey:@"routeAutomatic"]objectForKey:route];if(!automatic)automatic=[NSNumber numberWithBool:([p objectForKey:@"autoResume"]?[[p objectForKey:@"autoResume"]boolValue]:YES)&&![[p objectForKey:@"disabledRoutes"]containsObject:route]];[row setObject:automatic forKey:@"autoResume"];
   }else if([[p objectForKey:@"adapter"]isEqual:@"repovault"]){[row setObject:@"RepoVault"forKey:@"name"];[row setObject:@"home.artemlab.repovault"forKey:@"serviceLabel"];[row setObject:@"https://stunningly-emulated-kestrel.cloudpub.ru/"forKey:@"url"];}
   [row setObject:ALServiceName([row objectForKey:@"serviceLabel"],[row objectForKey:@"name"])forKey:@"name"];
   [rows addObject:row];
  }
 }
 return rows;
}
