// Run a new copy of a clean Windows bundle under Edge, never the installed JTC.
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL}=require('node:url');
const {spawn,execFileSync,spawnSync}=require('node:child_process');
const {once}=require('node:events');
const assert=require('node:assert/strict');
const {chromium}=require('playwright');

async function run(){
  if(!process.argv[2])throw Error('Pass the clean JTC folder. --native additionally tests online preview and real import.');
  const native=process.argv.includes('--native');
  const src=path.resolve(process.argv[2]);
  const tmp=path.resolve(__dirname,'../tmp');
  fs.mkdirSync(tmp,{recursive:true});
  for(const item of ['outputs','tmp'])assert(!fs.existsSync(path.join(src,item)),'Needs clean distribution');
  function idle(){
    const tasks=execFileSync('tasklist.exe',['/FO','CSV','/NH'],{windowsHide:true}).toString();
    assert(!/^"(allegro|capture)\.exe"/im.test(tasks),'Close no CAD applications. Defer native test.');
  }
  if(native)idle();
  const folder=fs.mkdtempSync(path.join(tmp,'jtc-qa-'));
  console.log('Test copy:',folder);
  const root=path.join(folder,'JTC');
  // Synchronous recursive copies can terminate Node on Windows under a CJK path.
  await fs.promises.cp(src,root,{recursive:true});
  const exe=path.join(root,'JTC.exe');
  const env={...process.env,TEMP:folder,TMP:folder};
  env.JTC_PCB_TEMP ||= tmp; // Keep the shared Cadence service outside this disposable copy.
  // Keep Node and Playwright in the test harness, not in the portable application's PATH.
  const remove=['PATH','NODE_PATH','PYTHONPATH','PYTHONHOME','VIRTUAL_ENV','TCL_LIBRARY','TK_LIBRARY'];
  if(!native)remove.push('CDSROOT');
  for(const key of Object.keys(env))if(remove.includes(key.toUpperCase()))delete env[key];
  env.PATH=['System32','.','System32/Wbem','System32/WindowsPowerShell/v1.0']
    .map(dir=>path.resolve(process.env.SystemRoot,dir)).join(path.delimiter);
  const verified=execFileSync(path.join(process.env.SystemRoot,'System32/cmd.exe'),
    ['/d','/c','Check-JTC.cmd -CheckOnly'],{cwd:root,env,windowsHide:true,timeout:30000});
  assert(verified.includes('[FILES_OK]'),'clean copy failed the distribution file check');
  assert(!fs.existsSync(path.join(root,'outputs')),'file check created a library');
  const child=spawn(exe,['--test-server'],{cwd:root,windowsHide:true,env});
  child.stderr.on('data',b=>console.error(b.toString().slice(-200)));
  let browser,page,busy=false;
  try{
    const [buf]=await once(child.stdout,'data',{signal:AbortSignal.timeout(18000)});
    const url=new URL(buf.toString().trim());
    assert.equal(url.hostname,'127.0.0.1');
    browser=await chromium.launch({channel:'msedge',headless:true});
    page=await browser.newPage({viewport:{width:1366,height:844}});
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.on('response',r=>{if(r.status()>=400)errors.push(r.status()+' '+new URL(r.url()).pathname)});
    await page.goto(url.href);
    await page.waitForFunction(()=>!!document.querySelector('#targetPathText').title);
    const target=await page.locator('#targetPathText').getAttribute('title');
    assert.equal(path.resolve(target).toLowerCase(),path.join(root,'outputs/JLC_CIS').toLowerCase());
    await page.click('#health');
    await page.waitForSelector('.health-list .preset-list');
    assert.match(await page.innerText('#dlgTitle'),/JTC \d+\.\d+\.\d+/);
    assert((await page.innerText('#bodyText')).includes('当前为空库'));
    assert((await page.innerText('#bodyText')).includes('32 位组件'));
    assert.equal(await page.getByRole('button',{name:'指定 16.6 安装目录'}).count(),native?0:1);
    assert(!fs.existsSync(target));
    await page.click('#accept');
    await page.route('**/api/health',r=>r.fulfill({json:[
      {level:'warn',title:'Cadence 16.6',detail:'缺少 Altium_Template1.brd，仅拦截需试板复核的新封装。'}
    ]}),{times:1});
    await page.click('#health');
    await page.waitForSelector('.health-list .preset-list');
    assert.match(await page.innerText('#bodyText'),/1 项提醒/);
    assert.equal(await page.getByRole('button',{name:'指定 16.6 安装目录'}).count(),1);
    await page.click('#accept');
    await page.click('[data-scene=star]');
    await page.waitForSelector('html[data-theme=star]');
    const wallpaper=process.argv.includes('--wallpaper');
    assert.equal(await page.locator('#starFilm').count(),wallpaper?1:0);
    if(wallpaper)await page.waitForFunction(()=>document.querySelector('#starFilm').readyState>=2);
    await page.click('[data-scene=flower]');
    await page.waitForSelector('html[data-theme=flower]');
    if(wallpaper){
      await page.waitForFunction(()=>document.querySelectorAll('#garden img').length===6&&
        [...document.querySelectorAll('#garden img')].every(img=>img.naturalWidth>0));
      await page.click('[data-scene=lime]');
      await page.waitForFunction(()=>document.querySelectorAll('#lime img').length>=36&&
        [...document.querySelectorAll('#lime img')].every(img=>img.naturalWidth>0));
      await page.click('#btnSettings');
      await page.click('[data-level=off]');
      await page.waitForSelector('html[data-wall=off]');
      await page.click('#accept');
      await page.click('[data-scene=flower]');
    }
    await page.click('#recentFailures');
    await page.locator('#modal #accept').click();
    await page.click('#marking');
    await page.waitForSelector('.marking-result section');
    assert.deepEqual(await page.locator('.marking-result b').allTextContents(),['100 kΩ','100 nF']);
    await page.fill('.marking-entry input','01D');
    await page.waitForFunction(()=>document.querySelector('.marking-result').textContent.includes('EIA-96'));
    assert.match(await page.innerText('.marking-result'),/1003/);
    await page.keyboard.press('Escape');
    await page.click('#btnSettings');
    await page.locator('#modal #accept').click();
    assert(!fs.existsSync(target));
    const file=body=>page.setInputFiles('#txt',{name:'bom.csv',mimeType:'text/csv',buffer:Buffer.from(body)});
    async function report(button,code){
      // Never modify the machine's clipboard in a test.
      await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',
        {configurable:true,value:{writeText:async text=>{window.copied=text}}}));
      await page.click(button);
      const summary=await page.innerText('#bodyText pre');
      assert.match(summary,/^JTC \d+\.\d+\.\d+/);
      assert(!summary.includes(code)&&!summary.includes('1+2')&&!summary.includes('\\'));
      await page.check('#bodyText input[type=checkbox]');
      assert((await page.innerText('#bodyText pre')).includes(code));
      await page.uncheck('#bodyText input[type=checkbox]');
      await page.click('#accept');
      assert.equal(await page.evaluate(()=>window.copied),summary);
    }
    const requests=[];
    page.on('request',req=>{
      if(new URL(req.url()).pathname==='/api/preview')requests.push(req.postDataJSON().text);
    });
    // Simulate prior local failures. No lookup, including after a previous CIS sync error.
    await page.route('**/api/failures',r=>r.fulfill({json:[
      ['C71','NETWORK'],['C72','NETWORK'],['C71','SERVICE'],['C72','PENDING'],['C73','PINS']
    ].map(([code,kind])=>({code,kind,action:'import',time:'2026-12-24T14:00:00Z',reason:kind}))}),{times:1});
    await page.click('#recentFailures');
    await page.waitForSelector('.failure-list');
    assert.equal(await page.locator('.failure-list section').count(),3);
    await page.click('.failure-tools button');
    assert.equal(await page.locator('#chipBox .chip').count(),1);
    assert.match(await page.innerText('#chipBox'),/C71/);
    assert(await page.isDisabled('#btnImport'));
    await page.click('#btnClearChips');
    assert.deepEqual(requests,[]);
    // Exercise the exact sample the user can copy out of the shipped guide.
    const guide=await browser.newPage({viewport:{width:375,height:760}});
    await guide.goto(pathToFileURL(path.join(root,'使用教程.html')).href);
    assert.match(await guide.innerText('body'),/仅供学习使用.*立即删除/);
    assert.equal(await guide.locator('a[href$="/issues"]').count(),1);
    assert(await guide.evaluate(()=>document.documentElement.scrollWidth<=innerWidth &&
      [...document.querySelectorAll('nav a')].every(a=>document.querySelector(a.hash))));
    const sample=await guide.innerText('#sample');
    await guide.close();
    await page.locator('#chipInput').evaluate((input,text)=>{
      const clipboardData=new DataTransfer();
      clipboardData.setData('text/plain',text);
      input.dispatchEvent(new ClipboardEvent('paste',{clipboardData,cancelable:true}));
    },sample);
    await page.waitForSelector('#bomDialog[open]');
    assert.equal(await page.locator('#reviewRows tr').count(),4);
    const exercise=await page.innerText('#reviewRows');
    for(const phrase of ['R1, R2','C5137636','待补号','不贴装'])assert(exercise.includes(phrase),phrase);
    await page.click('#reviewClose');
    assert.deepEqual(requests,[]);
    assert(!fs.existsSync(target));
    if(process.argv.includes('--xlsx')){
      await page.setInputFiles('#txt',process.argv[process.argv.indexOf('--xlsx')+1]);
      await page.waitForSelector('.sheet-choices button');
      assert.deepEqual(await page.locator('.sheet-choices button').allTextContents(),['备注','主板']);
      await page.getByRole('button',{name:'主板',exact:true}).click();
      await page.waitForSelector('#bomDialog[open]');
      assert.match(await page.innerText('#reviewTitle'),/主板/);
      const row=await page.innerText('#reviewRows');
      for(const text of ['行 7','R2','C99','100 kΩ','±1%'])assert(row.includes(text),text);
      await page.click('#reviewClose');
      assert.deepEqual(requests,[]);
      assert(!fs.existsSync(target));
    }
    await file('位号,立创编号,MPN,DNP\nC1,C42,=1+2,1\nC2,C43,\u200b＝3+4,1\nU1,C12,AA,\nU1,C18,BB,');
    await page.waitForSelector('#bomDialog[open]');
    assert(await page.isDisabled('#reviewGo'));
    assert.equal(await page.locator('#reviewRows .b-failed').count(),2);
    await report('#reviewReport','C12');
    assert(await page.isVisible('#bomDialog'));
    const pendingFile=page.waitForEvent('download');
    await page.click('#reviewExport');
    const saved=fs.readFileSync(await (await pendingFile).path(),'utf8');
    assert(saved.startsWith('\ufeff') && saved.includes('"\u0027=1+2"') && saved.includes('位号冲突'));
    assert(saved.includes('"\u0027\u200b＝3+4"'),'hidden prefix in spreadsheet cell');
    await page.click('#reviewClose');
    assert.deepEqual(requests,[]);
    await file('Designator,LCSC\nR1-R28,C121\nR17,C122\nR170,C123');
    await page.fill('#reviewSearch','r17');
    assert.equal(await page.locator('#reviewRows mark').count(),2);
    assert.equal(await page.locator('#reviewRows .b-failed').count(),2);
    await page.click('#reviewGo');
    assert.match(await page.innerText('#bodyText'),/1 个未显示/);
    await page.click('#cancel');
    await page.click('#reviewClose');
    assert.deepEqual(requests,[]);
    // Hold the first response long enough for a deterministic stop, then resume.
    let release;
    const wait=new Promise(resolve=>{release=resolve});
    const rated=[];
    const example=async route=>{
      const request=route.request().postDataJSON();
      const code=request.text;
      if(code==='C11')await wait;
      if(request.specs)rated.push(request);
      const voltage=code==='C33'?'16 V':code==='C44'&&request.recheck?'50 V':'';
      await route.fulfill({json:{code,model:'Test',sourceHash:'sample',symbol:[],pads:[],voltage}});
    };
    await page.route('**/api/preview',example);
    await file('Designator,LCSC Part #,MPN\nC1,C11,Test\nC2,C22,Wrong');
    await page.click('#reviewGo');
    await page.click('#reviewPause');
    release();
    await page.waitForSelector('#reviewResume:visible');
    assert.deepEqual(requests,['C11']);
    await page.click('#reviewResume');
    await page.waitForSelector('#reviewClose:enabled');
    assert.deepEqual(requests,['C11','C22']);
    assert.equal(await page.locator('#reviewRows .b-added').count(),1);
    assert((await page.innerText('#reviewRows')).includes('型号不一致'));
    if(!native){
      await page.click('#reviewGo');
      await page.waitForSelector('#modal[open]');
      assert.match(await page.innerText('#bodyText'),/CDSROOT/);
      await page.click('#cancel');
      assert(await page.isEnabled('#reviewGo'));
      await page.click('#reviewGo');
      await page.waitForSelector('#modal[open]');
      await page.click('#accept');
      await page.waitForSelector('.health-list .preset-list');
      await page.click('#accept');
      await page.click('#lastReview');
      assert(await page.isEnabled('#reviewGo'));
      assert.deepEqual(requests,['C11','C22']);
      assert(!fs.existsSync(target));
    }
    await page.click('#reviewClose');
    await file('位号,立创编号,额定电压\nC3,C33,50V\nC4,C44,50V');
    await page.click('#reviewGo');
    await page.waitForSelector('#reviewClose:enabled');
    assert(await page.isDisabled('#reviewGo'));
    assert.match(await page.innerText('#reviewDetail'),/额定电压不一致/);
    assert.equal(await page.getByText('我已按数据手册核对额定参数').count(),0);
    await page.locator('#reviewRows button',{hasText:'C44'}).click();
    await page.getByText('我已按数据手册核对额定参数').click();
    assert(await page.isEnabled('#reviewGo'));
    await page.getByText('撤销人工复核').click();
    assert(await page.isDisabled('#reviewGo'));
    await page.click('#reviewResume');
    await page.waitForSelector('#reviewClose:enabled');
    assert.deepEqual(rated,[{text:'C33',specs:true},{text:'C44',specs:true},
      {text:'C44',specs:true,recheck:'sample'}]);
    assert.equal(await page.locator('#reviewRows .b-added').count(),1);
    await page.click('#reviewClose');
    await page.unroute('**/api/preview',example);
    assert(!fs.existsSync(target));
    requests.length=0;
    if(!native){
      await page.fill('#chipInput','C3100 C3200');
      await page.click('#btnImport');
      await page.waitForSelector('#modal[open]');
      assert.match(await page.innerText('#bodyText'),/CDSROOT/);
      await page.click('#cancel');
      assert.equal(await page.locator('.edit-chip').count(),2);
      assert(await page.isEnabled('#btnPreview'));
      assert(!fs.existsSync(target));
      assert.deepEqual(requests,[]);
    }
    if(native){
      await file('位号,立创编号\nD1,C81598\nD2,C81598\nC1,\n');
      await page.click('#reviewGo');
      await page.waitForSelector('#reviewRows .b-added',{timeout:35000});
      await page.click('#reviewRows button');
      assert.equal(await page.locator('#reviewDetail .pad').count(),2);
      assert.equal(await page.locator('#reviewDetail .pin').count(),2);
      assert.deepEqual(requests,['C81598']);
      assert(!fs.existsSync(target),'preview wrote library');
      idle();
      busy=true;
      await page.click('#reviewGo');
      // 16.6 can take a minute per startup before it processes the placement script.
      await page.waitForSelector('#queueList .b-added,#queueList .b-failed',{timeout:540000});
      await page.waitForSelector('#chipInput:enabled');
      busy=false;
      assert.equal(await page.locator('#queueList .b-added').count(),1);
      await report('#copylog','C81598');
      assert.equal(await page.locator('#queueList .queue-row').count(),1);
      await page.click('#lastReview');
      assert.equal(await page.locator('#reviewRows .b-added').innerText(),'新增');
      await page.click('#reviewClose');
      for(const file of ['JLC_Library.olb','JLC_Personal.dbc','JLC_Personal.mdb'])
        assert(fs.statSync(path.join(target,file)).size>0,file);
      for(const ext of ['.pad','.psm','.dra'])
        assert(fs.readdirSync(path.join(target,'pcb')).some(s=>s.toLowerCase().endsWith(ext)),ext);
      await page.reload();
      await page.waitForSelector('[data-code="C81598"]');
      await page.locator('#partsBody [data-code="C81598"] input[type=checkbox]').check();
      await page.click('#exportProject');
      assert.match(await page.innerText('#bodyText'),/C81598/);
      assert.match(await page.innerText('#bodyText'),/OLB/);
      await page.click('#cancel');
      await page.click('#uncheck');
      await page.fill('#chipInput','C81598');
      idle();
      busy=true;
      await page.click('#btnImport');
      await page.waitForSelector('#queueList .b-reused,#queueList .b-failed',{timeout:45000});
      await page.waitForSelector('#chipInput:enabled');
      busy=false;
      assert.equal(await page.locator('#queueList .b-reused').count(),1);
      assert.equal(await page.locator('#inspStatus').innerText(),'复用');
      const db=path.join(target,'JLC_Personal.mdb');
      const original=fs.readFileSync(db);
      await page.click('#health');
      await page.waitForSelector('.health-list .preset-list');
      assert.match(await page.innerText('#bodyText'),/本目录 1 项索引、封装关联及版本库已核对/);
      assert.match(await page.innerText('#bodyText'),/Setup-CIS\.cmd|其他库/);
      const setup=spawnSync(path.join(process.env.SystemRoot,'System32/cmd.exe'),
        ['/d','/c','Setup-CIS.cmd -CheckOnly'],{cwd:root,env,windowsHide:true,timeout:30000});
      if(setup.error)throw setup.error;
      const conflict=setup.stdout.includes('[DSN_CONFLICT]');
      assert.equal(setup.status,conflict?1:0,'Setup-CIS.cmd check failed');
      assert(conflict||setup.stdout.includes('[SETUP_READY]'),'no setup result');
      if((await page.innerText('#bodyText')).includes('其他库'))assert(conflict,'same-name DSN was not protected');
      assert(original.equals(fs.readFileSync(db)),'health check changed original MDB');
      await page.click('#accept');
      await page.click('[data-cad=sch]');
      assert.equal(await page.locator('#cadCanvas .pin').count(),2);
      await page.click('#probe');
      await page.fill('.pin-map input','2');
      assert.equal(await page.locator('.pin-map .pin.linked-pin').getAttribute('data-pin'),'2');
      assert.equal(await page.locator('.pin-map .pad.linked-pin').getAttribute('data-pin'),'2');
      await page.keyboard.press('Escape');
      // Keep the exact input alongside this disposable copy for native board verification.
      const scratch=path.join(root,'tmp');
      const files=fs.readdirSync(scratch).filter(s=>s.startsWith('desk-'))
        .map(s=>path.join(scratch,s,'C81598.json')).filter(file=>fs.existsSync(file));
      assert.equal(files.length,1);
      fs.copyFileSync(files[0],path.join(folder,'C81598.json'),fs.constants.COPYFILE_EXCL);
    }
    await page.screenshot({path:path.join(folder,'screen.png')});
    assert.deepEqual(errors,[]);
    console.log('PASS Edge + portable JTC'+(native?' + C81598 preview / CAD / MDB / reuse':''));
  }catch(e){
    if(page)console.error(await page.locator('#chipFeedback,#queueList').allTextContents().catch(()=>[]));
    throw e;
  }finally{
    if(browser)await browser.close();
    if(!busy&&child.exitCode===null)child.kill();
    if(busy)child.unref();
  }
}
run().catch(err=>{console.error(err.message.slice(0,300));process.exitCode=1});
