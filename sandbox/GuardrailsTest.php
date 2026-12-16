<?php
use PHPUnit\Framework\TestCase;

if ( PHP_SAPI !== 'cli' ) {
    exit;
}
define( 'ABSPATH', __DIR__ . '/' );
function wp_get_environment_type() {
    return 'test';
}
require_once __DIR__ . '/guardrails.php';

final class GuardrailsTest extends TestCase {
    public function test_market_limits_include_boundary(): void {
        foreach ( array( 'PLN' => 5000, 'EUR' => 4000, 'TRY' => 10000 ) as $currency => $limit ) {
            self::assertSame( '', AgentReady_Guardrails::policy( $currency, $limit, array( 'uncategorized' ) ) );
            self::assertSame( 'agentready_limit', AgentReady_Guardrails::policy( $currency, $limit + 1, array( 'uncategorized' ) ) );
        }
    }

    public function test_unknown_currency_and_nonpositive_total(): void {
        foreach ( array( array( 'USD', 1 ), array( 'PLN', 0 ), array( 'PLN', -1 ) ) as $pair ) {
            self::assertSame( 'agentready_limit', AgentReady_Guardrails::policy( $pair[0], $pair[1], array( 'uncategorized' ) ) );
        }
    }

    public function test_every_category_must_be_allowed(): void {
        foreach ( array( array(), array( 'other' ), array( 'uncategorized', 'other' ) ) as $terms ) {
            self::assertSame( 'agentready_category', AgentReady_Guardrails::policy( 'PLN', 3813, $terms ) );
        }
    }

    public function test_review_matches_order_and_time_window(): void {
        $request = array( 'hash' => 'current', 'time' => 1000 );
        self::assertTrue( AgentReady_Guardrails::valid( $request, 'current', 1599 ) );
        self::assertFalse( AgentReady_Guardrails::valid( $request, 'changed', 1100 ) );
        self::assertFalse( AgentReady_Guardrails::valid( $request, 'current', 1600 ) );
        self::assertFalse( AgentReady_Guardrails::valid( $request, 'current', 999 ) );
        self::assertFalse( AgentReady_Guardrails::valid( array(), 'current', 1100 ) );
    }
}
