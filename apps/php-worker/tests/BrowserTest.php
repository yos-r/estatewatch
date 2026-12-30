<?php

declare(strict_types=1);

use EstateWatch\Browser\{BrowserConfig, BrowserException, BrowserSession};
use EstateWatch\Collection;
use EstateWatch\Normalization\{ListingContract, Terms};
use EstateWatch\Persistence\Database;
use EstateWatch\Sources\Tecnocasa\{Adapter, Mapper, Parser};
use Facebook\WebDriver\Exception\StaleElementReferenceException;
use Facebook\WebDriver\WebDriverBy;
use Facebook\WebDriver\WebDriverExpectedCondition as Expected;
use PHPUnit\Framework\Attributes\Group;
use PHPUnit\Framework\TestCase;
use Monolog\Handler\TestHandler;
use Monolog\Logger;

#[Group('browser')]
final class BrowserTest extends TestCase
{
    private const SITE = 'http://playground:8000/dynamic-listings/';
    private BrowserConfig $config;

    protected function setUp(): void
    {
        $this->config = BrowserConfig::environment();
        self::assertSame(0, $this->activeSessions());
    }

    protected function tearDown(): void
    {
        $deadline = hrtime(true) + 3_000_000_000;
        $active = $this->activeSessions();
        while ($active !== 0 && hrtime(true) < $deadline) {
            usleep(50_000);
            $active = $this->activeSessions();
        }
        self::assertSame(0, $active, 'The remote browser slot must be released');
    }

    public function testDynamicListingsAndCookieContinuity(): void
    {
        $browser = new BrowserSession($this->config);
        try {
            $browser->start();
            $driver = $browser->driver();
            self::assertNotEmpty($driver->getSessionID());
            self::assertSame(1, $this->activeSessions());
            $browser->navigate(self::SITE);
            self::assertSame(self::SITE, $driver->getCurrentURL());
            self::assertSame('Fictional property listings', $driver->getTitle());
            $card = WebDriverBy::cssSelector('#listings article[data-id]');
            $ready = WebDriverBy::id('ready');
            self::assertSame([], $driver->findElements($card));
            self::assertFalse($driver->findElement($ready)->isDisplayed());
            $browser->wait(Expected::presenceOfElementLocated($card), '#listings article presence');
            $browser->wait(Expected::visibilityOfElementLocated($ready), '#ready visibility');
            $browser->wait(Expected::elementTextContains($ready, 'Résultats disponibles'), '#ready text');

            $first = $driver->findElement($card);
            self::assertSame('Appartement à El Menzah', $first->findElement(WebDriverBy::xpath('./h2'))->getText());
            self::assertSame('demo-101', $first->getAttribute('data-id'));
            $driver->findElement(WebDriverBy::id('replace'))->click();
            $browser->wait(Expected::stalenessOf($first), 'first listing DOM replacement');
            try {
                $first->getText();
                self::fail('The old element reference should be stale');
            } catch (StaleElementReferenceException) {
                self::assertSame('demo-101', $driver->findElement($card)->getAttribute('data-id'));
            }
            $ids = fn (): array => $driver->executeScript(
                'return [...document.querySelectorAll(arguments[0])].map(card => card.dataset.id);',
                ['#listings article[data-id]']
            );
            $seen = array_unique($ids());
            $button = WebDriverBy::id('load-more');
            for ($batch = 1; $batch <= 2; $batch++) {
                $browser->wait(Expected::elementToBeClickable($button), '#load-more clickable')->click();
                $browser->wait(Expected::invisibilityOfElementLocated(WebDriverBy::id('loading')), '#loading hidden');
                $batchNumber = WebDriverBy::cssSelector("#listings[data-batch='$batch']");
                $browser->wait(Expected::presenceOfElementLocated($batchNumber), 'new batch marker');
                $current = $ids();
                $new = array_diff($current, $seen);
                if ($new === []) {
                    break;
                }
                self::assertGreaterThan(count($seen), count($current));
                $seen = array_values(array_unique($current));
            }
            self::assertSame(2, $batch);
            self::assertSame(['demo-101', 'demo-102', 'demo-103'], $seen);
            self::assertFalse($driver->findElement($button)->isEnabled());

            $browser->navigate(self::SITE . 'cookie/set');
            $cookie = $driver->manage()->getCookieNamed('estatewatch_demo')->toArray();
            self::assertSame('/dynamic-listings/cookie', $cookie['path']);
            self::assertTrue($cookie['httpOnly']);
            self::assertGreaterThan(time(), $cookie['expiry']);
            $browser->navigate(self::SITE . 'cookie/check');
            $browser->wait(Expected::urlIs(self::SITE . 'cookie/check'), 'cookie URL changed');
            self::assertSame('present', $driver->findElement(WebDriverBy::id('cookie-state'))->getText());
            $browser->navigate(self::SITE . 'cookie/expire');
            $browser->navigate(self::SITE . 'cookie/check');
            self::assertSame('absent', $driver->findElement(WebDriverBy::id('cookie-state'))->getText());
            $browser->navigate(self::SITE . 'cookie/set');
        } finally {
            $browser->quit();
        }
    }

    public function testFailureIsBoundedAndSessionIsReleased(): void
    {
        $artifacts = sys_get_temp_dir() . '/estatewatch-browser-' . bin2hex(random_bytes(6));
        $browser = new BrowserSession(new BrowserConfig(
            endpoint: $this->config->endpoint, waitSeconds: 1, diagnosticsDirectory: $artifacts,
        ));
        $directory = $artifacts . '/playground/test-timeout';
        try {
            $browser->start();
            $browser->navigate(self::SITE . 'cookie/check');
            self::assertSame('absent', $browser->driver()->findElement(WebDriverBy::id('cookie-state'))->getText());
            $browser->navigate(self::SITE . 'failed');
            try {
                $browser->wait(Expected::presenceOfElementLocated(WebDriverBy::id('listings')), '#listings');
                self::fail('A missing listing container must time out');
            } catch (BrowserException $failure) {
                self::assertSame('explicit_wait_timeout', $failure->category);
                $browser->diagnostics(['source' => 'playground', 'run_id' => 'test-timeout'],
                    $failure->category, $failure->operation, $failure->condition);
                $metadata = json_decode(file_get_contents($directory . '/failure.json'), true, flags: JSON_THROW_ON_ERROR);
                self::assertSame(self::SITE . 'failed', $metadata['current_url']);
                self::assertSame('#listings', $metadata['condition']);
                self::assertFileExists($directory . '/page.png');
                self::assertFileExists($directory . '/outline.html');
            }
        } finally {
            try {
                $browser->quit();
            } finally {
                foreach (glob($directory . '/*') as $path) {
                    unlink($path);
                }
                if (is_dir($directory)) {
                    rmdir($directory);
                    rmdir(dirname($directory));
                    rmdir($artifacts);
                }
            }
        }
    }

    public function testClosingAnExtraTabLeavesSessionAlive(): void
    {
        $browser = new BrowserSession($this->config);
        try {
            $browser->start();
            $driver = $browser->driver();
            $original = $driver->getWindowHandle();
            $driver->switchTo()->newWindow('tab');
            self::assertCount(2, $driver->getWindowHandles());
            $driver->close();
            $driver->switchTo()->window($original);
            self::assertSame([$original], $driver->getWindowHandles());
            self::assertSame(1, $this->activeSessions());
        } finally {
            $browser->quit();
        }
    }

    public function testProductionPagerAndTransactionalReplayInThePlayground(): void
    {
        $db = Database::connect();
        $code = 'test_tecnocasa_' . bin2hex(random_bytes(6));
        $db->prepare('INSERT INTO sources (code, display_name) VALUES (?, ?)')->execute([$code, 'Fictional browser fixtures']);
        $source = ['code' => $code, 'base_url' => 'http://playground:8000',
            'extraction_strategy' => 'browser', 'worker_language' => 'php', 'parser_version' => '1.0.0'];
        $shared = __DIR__ . '/../../../shared';
        $contract = new ListingContract($shared . '/schemas/listing.schema.json');
        $mapper = new Mapper($contract, new Terms($shared . '/dictionaries/normalization.json'));
        $listings = $db->prepare('SELECT external_id, amount, content_hash, first_seen_at, last_seen_at, record
            FROM listings WHERE source_code = ? ORDER BY external_id');
        $runs = $db->prepare('SELECT status, metrics FROM scrape_runs WHERE source_code = ? ORDER BY started_at');
        $handler = new TestHandler();
        $logger = new Logger('browser-fixture', [$handler]);
        try {
            $browser = new BrowserSession($this->config);
            $adapter = new Adapter($browser, new Parser(), $source['base_url'] . Parser::INDEX_PATH, 2, 0);
            $collection = new Collection($db, null, $adapter, $mapper, $contract, $logger, $browser);
            self::assertSame(0, $collection->run($source, 2, 2), json_encode($handler->getRecords()));
            $listings->execute([$code]);
            $first = $listings->fetchAll();
            self::assertSame(0, $this->activeSessions());
            // Use a new per-run session object as the CLI does.
            $browser = new BrowserSession($this->config);
            $adapter = new Adapter($browser, new Parser(), $source['base_url'] . Parser::INDEX_PATH, 2, 0);
            $collection = new Collection($db, null, $adapter, $mapper, $contract, $logger, $browser);
            self::assertSame(0, $collection->run($source, 2, 2), json_encode($handler->getRecords()));
            $listings->execute([$code]);
            $second = $listings->fetchAll();
            self::assertSame(['910001', '910002'], array_column($second, 'external_id'));
            self::assertSame(['385500.125', null], array_column($second, 'amount'));
            self::assertSame(array_column($first, 'first_seen_at'), array_column($second, 'first_seen_at'));
            foreach ($second as $index => $row) {
                self::assertGreaterThan($first[$index]['last_seen_at'], $row['last_seen_at']);
                $record = json_decode($row['record'], true, flags: JSON_THROW_ON_ERROR);
                $record['metadata']['raw_attributes'] = (object) $record['metadata']['raw_attributes'];
                $contract->validate($record);
                self::assertSame($row['content_hash'], ListingContract::hash($record));
            }
            $history = $db->prepare('SELECT COUNT(*) FROM listing_snapshots s JOIN listings l ON l.id = s.listing_id WHERE l.source_code = ?');
            $history->execute([$code]);
            self::assertSame(2, (int) $history->fetchColumn());
            $runs->execute([$code]);
            $stats = $runs->fetchAll();
            self::assertSame(['success', 'success'], array_column($stats, 'status'));
            $firstMetrics = json_decode($stats[0]['metrics'], true, flags: JSON_THROW_ON_ERROR);
            $secondMetrics = json_decode($stats[1]['metrics'], true, flags: JSON_THROW_ON_ERROR);
            self::assertSame(2, $firstMetrics['inserted']);
            self::assertSame(2, $secondMetrics['unchanged']);
            self::assertSame(1, $secondMetrics['browser_sessions_created']);
            self::assertSame(4, $secondMetrics['browser_navigations']);
            if (getenv('BROWSER_TEST_METRICS') === '1') {
                fwrite(STDERR, json_encode(array_intersect_key($secondMetrics, array_flip([
                    'duration_ms', 'browser_start_ms', 'browser_navigation_ms', 'browser_wait_ms', 'parse_ms',
                    'persistence_ms', 'discovered', 'parsed', 'validated', 'browser_sessions_created', 'browser_navigations',
                ])), JSON_THROW_ON_ERROR) . PHP_EOL);
            }
        } finally {
            $db->prepare('DELETE s FROM listing_snapshots s JOIN listings l ON l.id = s.listing_id WHERE l.source_code = ?')->execute([$code]);
            foreach (['listings', 'scrape_runs'] as $table) {
                $db->prepare("DELETE FROM $table WHERE source_code = ?")->execute([$code]);
            }
            $db->prepare('DELETE FROM sources WHERE code = ?')->execute([$code]);
        }
    }

    public function testHttpDenialIsClassifiedAndCanBeCleanedUp(): void
    {
        $browser = new BrowserSession($this->config);
        try {
            $browser->start();
            $this->expectException(BrowserException::class);
            $this->expectExceptionMessage('access_denied');
            $browser->navigate(self::SITE . 'denied');
        } finally {
            $browser->quit();
        }
    }

    private function activeSessions(): int
    {
        $data = json_decode(file_get_contents(rtrim($this->config->endpoint, '/') . '/status', false,
            stream_context_create(['http' => ['timeout' => 3]])), true, flags: JSON_THROW_ON_ERROR);
        $nodes = $data['value']['nodes'] ?? [];
        self::assertNotEmpty($nodes, 'Selenium status must expose a browser node');
        $count = 0;
        foreach ($nodes as $node) {
            foreach ($node['slots'] as $slot) {
                $count += (int) ($slot['session'] !== null);
            }
        }
        return $count;
    }
}
