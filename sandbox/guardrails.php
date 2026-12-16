<?php
/**
 * Plugin Name: AgentReady Local Guardrails
 * Description: Require operator approval for local simulated payments.
 * Version: 0.1.0
 * Text Domain: agentready
 */

defined( 'ABSPATH' ) || exit;

final class AgentReady_Guardrails {
    private const LIMITS = array( 'PLN' => 5000, 'EUR' => 4000, 'TRY' => 10000 );
    private const CATEGORIES = array( 'uncategorized' );
    private const REQUEST = '_agentready_review';
    private const TTL = 600;

    public static function policy( string $currency, int $amount, array $categories ): string {
        if ( ! isset( self::LIMITS[ $currency ] ) || $amount <= 0 || $amount > self::LIMITS[ $currency ] ) {
            return 'agentready_limit';
        }
        if ( ! $categories || array_diff( $categories, self::CATEGORIES ) ) {
            return 'agentready_category';
        }
        return '';
    }

    public static function valid( array $request, string $fingerprint, int $now ): bool {
        return isset( $request['hash'], $request['time'] )
            && is_string( $request['hash'] ) && is_int( $request['time'] )
            && $now >= $request['time'] && $now - $request['time'] < self::TTL
            && hash_equals( $request['hash'], $fingerprint );
    }

    public static function block_protocol( $response, $handler, $request ) {
        if ( preg_match( '~^/(?:ucp/v1/checkout-sessions|acp/v1/checkout_sessions)/[^/]+/complete/?$~i', $request->get_route() ) ) {
            return new WP_Error( 'agentready_unverified', __( 'Protocol completion is disabled during review.', 'agentready' ), array( 'status' => 403 ) );
        }
        return $response;
    }

    private static function inspect( $order ) {
        if ( ! $order instanceof WC_Order || ! $order->has_status( 'pending' )
            || 'agentready_mock' !== $order->get_payment_method() || ! $order->needs_payment()
            || get_woocommerce_currency() !== $order->get_currency() || 2 !== wc_get_price_decimals() ) {
            return new WP_Error( 'agentready_invalid', __( 'A pending local mock order is required.', 'agentready' ) );
        }
        $items = $order->get_items();
        $ids   = array_unique( array_map( static fn( $line ) => $line->get_product_id(), $items ) );
        $terms = $ids ? wp_get_object_terms( $ids, 'product_cat', array( 'fields' => 'all_with_object_id' ) ) : array();
        if ( is_wp_error( $terms ) || ! $terms || array_diff( $ids, wp_list_pluck( $terms, 'object_id' ) ) ) {
            return new WP_Error( 'agentready_category', __( 'Missing product category.', 'agentready' ) );
        }
        $currency = $order->get_currency();
        $amount   = (int) round( (float) $order->get_total() * 100 );
        $error    = self::policy( $currency, $amount, wp_list_pluck( $terms, 'slug' ) );
        if ( $error ) {
            return new WP_Error( $error, __( 'Order outside local spending or category policy.', 'agentready' ) );
        }
        $lines = array();
        foreach ( $items as $item ) {
            $lines[] = array( $item->get_product_id(), $item->get_variation_id(), $item->get_quantity(), $item->get_total(), $item->get_total_tax() );
        }
        $shipping = array();
        foreach ( $order->get_shipping_methods() as $method ) {
            $shipping[] = array( $method->get_method_id(), $method->get_instance_id(), $method->get_total() );
        }
        $summary = array( $order->get_id(), $currency, $amount, $lines, $shipping );
        $data = wp_json_encode( array( $summary, $order->get_address(), $order->get_address( 'shipping' ), $order->get_customer_id(), $order->get_coupon_codes() ) );
        if ( ! $data ) {
            return new WP_Error( 'agentready_invalid', __( 'Order data unavailable.', 'agentready' ) );
        }
        return array( 'hash' => wp_hash( $data ), 'summary' => $summary );
    }

    public static function review( $order ) {
        $state = self::inspect( $order );
        if ( is_wp_error( $state ) ) {
            throw new Automattic\WooCommerce\StoreApi\Exceptions\RouteException( $state->get_error_code(), $state->get_error_message(), 403 );
        }
        $order->update_meta_data( self::REQUEST, array( 'hash' => $state['hash'], 'time' => time() ) );
        $order->save_meta_data();
        throw new Automattic\WooCommerce\StoreApi\Exceptions\RouteException(
            'agentready_review', __( 'Pending operator review. Do not retry checkout.', 'agentready' ), 409
        );
    }

    public static function approve( $args, $options ) {
        if ( ! current_user_can( 'manage_woocommerce' ) || isset( $options['yes'] ) || ! stream_isatty( STDIN )
            || ! preg_match( '/^[1-9][0-9]*$/D', $args[0] ?? '' ) ) {
            WP_CLI::error( __( 'Interactive store manager approval required.', 'agentready' ) );
        }
        $id = absint( $args[0] );
        $order = wc_get_order( $id );
        $state = self::inspect( $order );
        if ( is_wp_error( $state ) || ! self::valid( (array) $order->get_meta( self::REQUEST ), $state['hash'], time() ) ) {
            WP_CLI::error( __( 'Order changed, expired or not eligible.', 'agentready' ) );
        }
        WP_CLI::log( __( 'Order, currency, minor units, product/variant/quantity/net/tax, shipping:', 'agentready' ) );
        WP_CLI::log( wp_json_encode( $state['summary'] ) );
        WP_CLI::confirm( __( 'Approve this simulated payment?', 'agentready' ) );
        $order = wc_get_order( $id );
        $fresh = self::inspect( $order );
        if ( is_wp_error( $fresh ) || $fresh['hash'] !== $state['hash']
            || ! self::valid( (array) $order->get_meta( self::REQUEST ), $fresh['hash'], time() )
            || ! add_option( 'agentready_claim_' . $id, 'claimed', '', false ) ) {
            WP_CLI::error( __( 'Stale or already claimed. Check order manually.', 'agentready' ) );
        }
        if ( ! $order->payment_complete() || ! wc_get_order( $id )->is_paid() ) {
            WP_CLI::error( __( 'Check order status before proceeding.', 'agentready' ) );
        }
        WP_CLI::success( __( 'Simulated payment complete.', 'agentready' ) );
    }
}

if ( 'local' === wp_get_environment_type() ) {
    add_action( 'woocommerce_store_api_checkout_order_processed', array( AgentReady_Guardrails::class, 'review' ), 1 );
    add_filter( 'rest_request_before_callbacks', array( AgentReady_Guardrails::class, 'block_protocol' ), 10, 3 );
    add_filter( 'agentready_mock_allowed', '__return_false', PHP_INT_MAX );
    if ( defined( 'WP_CLI' ) && WP_CLI ) {
        WP_CLI::add_command( 'agentready approve', array( AgentReady_Guardrails::class, 'approve' ) );
    }
}
