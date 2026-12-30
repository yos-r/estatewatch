<?php

declare(strict_types=1);

namespace EstateWatch\Browser;

use Facebook\WebDriver\Remote\RemoteWebDriver;
use RuntimeException;
use Throwable;

final class BrowserDiagnostics
{
    public static function write(
        string $root,
        array $context,
        string $category,
        string $operation,
        ?string $condition,
        ?RemoteWebDriver $driver,
        ?string $url,
        bool $localPage,
    ): void {
        $directory = $root . '/' . $context['source'] . '/' . $context['run_id'];
        if (!is_dir($directory) && !mkdir($directory, 0700, true)) {
            throw new RuntimeException('Cannot create browser diagnostics directory');
        }
        $metadata = [
            'source' => $context['source'], 'run_id' => $context['run_id'], 'category' => $category,
            'operation' => $operation, 'condition' => $condition, 'requested_url' => $url,
            'session_allocated' => $driver !== null,
        ];
        try {
            if ($driver !== null) {
                $page = $driver->executeScript(<<<'JS'
                    const url = new URL(location.href);
                    const copy = document.createElement('main');
                    for (const node of Array.from(document.querySelectorAll('body h1, body h2, body a, body article, body section, body div')).slice(0, 250)) {
                        const tag = document.createElement(node.localName);
                        tag.className = [...node.classList].filter(name =>
                            /^(?:estate-(?:card|detail|title|content)|estates-list|result-list|pagination|loader-overlay)$/.test(name)).join(' ');
                        copy.append(tag);
                    }
                    return {url: url.origin + url.pathname, title: document.title, outline: copy.outerHTML};
                    JS);
                $metadata['current_url'] = $page['url'];
                // Live titles, page text, attribute values and screenshots can contain personal data.
                if ($localPage) {
                    $metadata['title'] = $page['title'];
                    $driver->takeScreenshot($directory . '/page.png');
                }
                self::save($directory . '/outline.html', $page['outline']);
                try {
                    $levels = array_column($driver->manage()->getLog('browser'), 'level');
                    $metadata['browser_log_levels'] = array_count_values($levels);
                } catch (Throwable) {
                    $metadata['browser_log_levels'] = null;
                }
            }
        } catch (Throwable $failure) {
            $metadata['capture_error'] = $failure::class;
        }
        self::save($directory . '/failure.json', json_encode($metadata, JSON_THROW_ON_ERROR | JSON_PRETTY_PRINT));
    }

    private static function save(string $path, string $data): void
    {
        if (file_put_contents($path, $data) === false) {
            throw new RuntimeException('Could not write browser diagnostic artifact');
        }
    }
}
