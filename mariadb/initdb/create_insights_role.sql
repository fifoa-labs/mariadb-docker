-- Only create the reporting role on first initialization. Never create a public login with a hardcoded password.
CREATE ROLE IF NOT EXISTS `insights`;
