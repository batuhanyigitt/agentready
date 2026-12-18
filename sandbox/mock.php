<?php
defined( 'ABSPATH' ) || exit;
if ( 'local' !== wp_get_environment_type() ) {
    return;
}
add_filter( 'pre_option_woocommerce_coming_soon', static fn() => 'no' );
add_filter( 'pre_wp_mail', '__return_false' );
add_filter( 'pre_option_ucpwc_stripe_secret_key', '__return_empty_string' );
add_filter( 'pre_option_woocommerce_stripe_settings', '__return_empty_array' );
add_filter( 'woocommerce_payment_gateways', static function () {
    class AgentReady_Mock extends WC_Payment_Gateway {
        public function __construct() {
            $this->id = 'agentready_mock';
            $this->title = __( 'Simulated payment', 'agentready' );
            $this->enabled = 'yes';
        }
        public function process_payment( $order_id ) {
            $order = wc_get_order( $order_id );
            if ( ! $order || ! $order->needs_payment() || ! apply_filters( 'agentready_mock_allowed', true ) ) {
                return array( 'result' => 'failure' );
            }
            $order->payment_complete();
            return array( 'result' => 'success', 'redirect' => $this->get_return_url( $order ) );
        }
    }
    return array( 'AgentReady_Mock' );
}, PHP_INT_MAX );

// UCPWC 0.1.0 adds raw catalogue and flat-rate prices without fixture tax.
// Correct only the single-item, standard-rate sandbox contract.
add_filter( 'rest_request_after_callbacks', static function ( $response, $handler, $request ) {
    if ( ! ( $response instanceof WP_REST_Response ) || $response->get_status() >= 300
        || ! in_array( $request->get_method(), array( 'POST', 'PUT' ), true )
        || ! preg_match( '~^/ucp/v1/checkout-sessions(?:/[a-zA-Z0-9-]+)?$~D', $request->get_route() )
        || ! class_exists( 'UCPWC_Checkout' ) || ! get_option( 'agentready_configured' ) ) {
        return $response;
    }
    $doc = $response->get_data();
    if ( 'ready_for_complete' !== ( $doc['status'] ?? '' )
        || array( 'subtotal', 'fulfillment', 'total' ) !== array_column( $doc['totals'], 'type' )
        || 1 !== count( $doc['line_items'] ) || wc_prices_include_tax() || ! wc_tax_enabled() ) {
        return $response;
    }
    list( $dest ) = UCPWC_Checkout::selected_fulfillment( $doc );
    $country = $dest['address_country'] ?? '';
    if ( ! in_array( $country, array( 'PL', 'DE', 'TR' ), true ) ) {
        return $response;
    }
    $rates = WC_Tax::find_rates( array(
        'country' => $country, 'state' => $dest['address_region'] ?? '',
        'postcode' => $dest['postal_code'] ?? '', 'city' => $dest['address_locality'] ?? '',
    ) );
    $shipping_rates = array_filter( $rates, static fn( $rate ) => 'yes' === $rate['shipping'] );
    $items = WC_Tax::calc_tax( $doc['totals'][0]['amount'] / 100, $rates );
    $shipping = WC_Tax::calc_shipping_tax( $doc['totals'][1]['amount'] / 100, $shipping_rates );
    $tax = (int) round( 100 * ( array_sum( $items ) + array_sum( $shipping ) ) );
    if ( $tax <= 0 ) {
        return $response;
    }

    // Completion reads the persisted document. Never overwrite a newer session on replay.
    global $wpdb;
    $original = wp_json_encode( $doc );
    $total = array_pop( $doc['totals'] );
    $total['amount'] += $tax;
    $doc['totals'][] = array( 'type' => 'tax', 'amount' => $tax );
    $doc['totals'][] = $total;
    $updated = $wpdb->query( $wpdb->prepare(
        "UPDATE {$wpdb->prefix}ucpwc_sessions SET doc = %s WHERE id = %s AND BINARY doc = %s",
        wp_json_encode( $doc ), $doc['id'], $original
    ) );
    if ( 1 !== $updated && wp_json_encode( $doc ) !== $wpdb->get_var( $wpdb->prepare(
        "SELECT doc FROM {$wpdb->prefix}ucpwc_sessions WHERE id = %s", $doc['id']
    ) ) ) {
        return new WP_Error( 'agentready_session_changed', __( 'Checkout session changed.', 'agentready' ), array( 'status' => 409 ) );
    }
    $response->set_data( $doc );
    return $response;
}, 10, 3 );
