const {chromium}=require(process.env.SURYA_PLAYWRIGHT_MODULE);
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
(async()=>{
 const origin=process.argv[2];
 assert(/^http:\/\/localhost:\d+$/.test(origin),'Disposable test server only');
 const browser=await chromium.launch({headless:true,executablePath:process.env.SURYA_BROWSER_EXECUTABLE});
 try {
  const page=await browser.newPage();const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const widths=[320,360,375,390,412,430,768,1440];
  const check=async(name,width)=>{
   await page.evaluate(()=>document.fonts.ready);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),`${name} overflow ${width}`);
   assert.equal(await page.locator('.sv-mobile-dock:visible').count(),0);
   const button=await page.locator('.auth-submit').boundingBox();assert(button.height>=44);
   if(process.env.SURYA_BROWSER_ARTIFACTS){
    fs.mkdirSync(process.env.SURYA_BROWSER_ARTIFACTS,{recursive:true});
    await page.screenshot({path:path.join(process.env.SURYA_BROWSER_ARTIFACTS,`auth-${name}-${width}.png`),fullPage:true});
   }
  };
  for(const [n,width] of widths.entries()){
   await page.setViewportSize({width,height:900});
   await page.goto(origin+'/login/');await check('login',width);
   assert.equal(await page.locator('#id_phone').getAttribute('inputmode'),'tel');
   await page.goto(origin+'/register/');await check('register',width);
   assert.equal(await page.locator('#id_email').getAttribute('required'),null);
   await page.goto(origin+'/password-reset/mobile/');await check('request',width);
   await page.locator('#id_phone').fill('9876501'+String(n).padStart(3,'0'));
   await page.locator('.auth-submit').click();await page.waitForURL('**/mobile/verify/');await check('verify',width);
   assert.equal(await page.locator('#id_code').getAttribute('inputmode'),'numeric');
   // Fixed value is generated only by the isolated Python test patch.
   await page.locator('#id_code').fill('234567');await page.locator('.auth-submit').click();
   await page.waitForURL('**/mobile/new/');await check('new-password',width);
   await page.locator('#id_new_password1').fill('New-browser-password-938!');
   await page.locator('#id_new_password2').fill('New-browser-password-938!');
   await page.locator('.auth-submit').click();await page.waitForURL('**/login/');
  }
  await page.locator('#id_phone').fill('9876501007');await page.locator('#id_password').fill('New-browser-password-938!');
  await page.locator('[data-password-toggle]').click();assert.equal(await page.locator('#id_password').getAttribute('type'),'text');
  await page.locator('.auth-submit').click();await page.waitForURL('**/account/');
  const context=await browser.newContext();const fresh=await context.newPage();
  await fresh.goto(origin+'/register/');await fresh.locator('#id_phone').fill('8765432199');
  await fresh.locator('#id_password1').fill('Registered-browser-password-731!');await fresh.locator('#id_password2').fill('Registered-browser-password-731!');
  await fresh.locator('.auth-submit').click();await fresh.waitForURL('**/account/');
  assert.deepEqual(errors,[]);
  console.log('Five auth screens at eight widths, optional email registration, mobile login and single-use reset completed.');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
