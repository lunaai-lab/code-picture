pub mod helpers {
    pub fn shout(message: &str) -> String {
        loud(message)
    }

    fn loud(message: &str) -> String {
        message.to_uppercase()
    }
}
