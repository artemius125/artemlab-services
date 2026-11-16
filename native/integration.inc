#ifdef GUI_INTEGRATION_TEST
-(void)integrationBegin:(id)sender {
 [self addProfile:nil];NSMutableDictionary *p=[self selected];NSString *pid=[p objectForKey:@"id"];[[NSUserDefaults standardUserDefaults]setObject:pid forKey:@"IntegrationProfile"];[[NSUserDefaults standardUserDefaults]synchronize];
 NSString *fifo=[SupportPath()stringByAppendingPathComponent:@"test-token.fifo"];FILE *f=fopen([fifo fileSystemRepresentation],"r");char buf[4097]={0};size_t n=f?fread(buf,1,4096,f):0;if(f)fclose(f);unlink([fifo fileSystemRepresentation]);NSString *token=[[[NSString alloc]initWithBytes:buf length:n encoding:NSUTF8StringEncoding]autorelease];memset(buf,0,sizeof(buf));token=[token stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
 [nameField setStringValue:@"Тест Cocoa — только синтетические данные"];[portField setStringValue:@"18096"];[exposure selectItemAtIndex:1];[self modeChanged:nil];[continuous setState:NSOffState];[duration setIntValue:5];[tokenField setStringValue:token?:@""];[self start:nil];[NSTimer scheduledTimerWithTimeInterval:1 target:self selector:@selector(integrationPoll:)userInfo:[NSDate date]repeats:YES];
}
-(void)integrationPoll:(NSTimer *)timer {
 NSString *pid=[[NSUserDefaults standardUserDefaults]stringForKey:@"IntegrationProfile"];NSString *url=[urls objectForKey:pid];NSString *state=[statuses objectForKey:pid]?:@"unknown";NSMutableDictionary *r=[NSMutableDictionary dictionaryWithObjectsAndKeys:pid,@"profile",state,@"state",[NSNumber numberWithBool:[tasks objectForKey:pid]!=nil],@"running",nil];if(url)[r setObject:url forKey:@"url"];[r setObject:[logs objectForKey:pid]?:@"" forKey:@"log"];[r writeToFile:[SupportPath()stringByAppendingPathComponent:@"Integration.plist"]atomically:YES];
 if(-[[timer userInfo]timeIntervalSinceNow]>40){[self stop:nil];}
 if(-[[timer userInfo]timeIntervalSinceNow]>45&&![tasks objectForKey:pid]){
  [r setObject:[NSNumber numberWithBool:[state hasPrefix:@"Остановлено"]]forKey:@"removal_confirmed"];[r writeToFile:[SupportPath()stringByAppendingPathComponent:@"Integration.plist"]atomically:YES];DeleteToken(pid);for(NSInteger i=(NSInteger)[profiles count]-1;i>=0;i--)if([[[profiles objectAtIndex:i]objectForKey:@"id"]isEqual:pid])[profiles removeObjectAtIndex:i];[self persist];[[NSUserDefaults standardUserDefaults]removeObjectForKey:@"IntegrationProfile"];[timer invalidate];[NSApp terminate:nil];
 }
}
#endif
