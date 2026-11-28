const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.SURYA_PLAYWRIGHT_MODULE || 'playwright');

const [origin, slug, productId, photoId] = process.argv.slice(2);
const output = process.env.SURYA_BROWSER_ARTIFACTS;

(async () => {
  const browser = await chromium.launch({headless: true, executablePath: process.env.SURYA_BROWSER_EXECUTABLE});
  try {
    const context = await browser.newContext();
    await context.route('https://res.cloudinary.com/verified-cloud/image/upload/v1/media/svm/**', route => {
      const isThumb = route.request().url().includes('/thumbnails/');
      const label = isThumb ? 'VERIFIED THUMBNAIL' : 'VERIFIED CLOUD IMAGE';
      return route.fulfill({
        contentType: 'image/svg+xml',
        body: `<svg xmlns="http://www.w3.org/2000/svg" width="720" height="720"><rect width="720" height="720" fill="#e8f2e9"/><rect x="160" y="80" width="400" height="560" rx="40" fill="#007a43"/><text x="360" y="350" text-anchor="middle" fill="white" font-size="32">${label}</text></svg>`,
      });
    });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    fs.mkdirSync(output, {recursive: true});

    async function assertImage(locator, label) {
      await locator.waitFor({state: 'visible'});
      await locator.evaluate(image => image.decode());
      assert(await locator.evaluate(image => image.complete && image.naturalWidth > 0), `${label} is broken`);
    }

    for (const width of [390, 1440]) {
      await page.setViewportSize({width, height: 1000});

      await page.goto(origin + '/category/dog/', {waitUntil: 'networkidle'});
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true);
      const cardImage = page.locator('[data-product-card] [data-card-image]').first();
      await assertImage(cardImage, 'product-card thumbnail');
      await page.screenshot({path: path.join(output, `product-listing-${width}.png`), fullPage: true});
      await cardImage.evaluate(image => image.dispatchEvent(new Event('error')));
      assert.equal(await page.locator('[data-product-card] [data-card-photo-missing]').first().isVisible(), true);

      await page.goto(origin + `/product/${slug}/`, {waitUntil: 'networkidle'});
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true);
      await assertImage(page.locator('[data-product-main-image]'), 'product-detail original');
      await page.screenshot({path: path.join(output, `product-detail-${width}.png`), fullPage: true});
      await page.locator('[data-product-main-image]').evaluate(image => image.dispatchEvent(new Event('error')));
      assert.equal(await page.locator('[data-variant-image-missing]').isVisible(), true);
      await page.reload({waitUntil: 'networkidle'});
      await page.locator('label.buying-option:has(input[data-name="2 KG"])').click();
      assert.equal(await page.locator('[data-product-price]').innerText(), '₹850.00');
      await page.screenshot({path: path.join(output, `variant-selection-${width}.png`), fullPage: true});

      await page.goto(origin + '/shop-by-category/', {waitUntil: 'networkidle'});
      await assertImage(page.locator('.category-discovery-card__image img').first(), 'category image');
      await page.screenshot({path: path.join(output, `category-page-${width}.png`), fullPage: true});

      await page.goto(origin + '/crm/login/');
      await page.getByLabel('Username').fill('hybrid-media-staff');
      await page.getByLabel('Password').fill('Hybrid-media-fixture-482!');
      await page.getByRole('button', {name: 'Sign in to CRM'}).click();
      await page.waitForURL('**/crm/');
      await page.goto(origin + `/crm/inventory/${productId}/images/${photoId}/`, {waitUntil: 'networkidle'});
      await assertImage(page.locator('.catalog-gallery img'), 'CRM thumbnail');
      await page.screenshot({path: path.join(output, `crm-image-preview-${width}.png`), fullPage: true});
      const crmOverflow = await page.evaluate(() => ({
        fits: document.documentElement.scrollWidth <= innerWidth + 1,
        width: innerWidth,
        scrollWidth: document.documentElement.scrollWidth,
        offenders: [...document.querySelectorAll('body *')]
          .filter(element => element.getBoundingClientRect().right > innerWidth + 1)
          .map(element => ({tag: element.tagName, className: String(element.className), right: element.getBoundingClientRect().right}))
          .slice(-8),
      }));
      assert.equal(crmOverflow.fits, true, JSON.stringify(crmOverflow));
      await context.clearCookies();
    }
    assert.deepEqual(errors, []);
    console.log('Hybrid media browser verification passed at 390px and 1440px.');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
